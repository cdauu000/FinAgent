"""One local cold-worker slot, persisted parent budget and OS-reclaim fence.

No model footprint is guessed: the whole process-tree cap reserves runtime/models,
decoded buffers and IPC together. Actual model qualification remains a separate gate.
One coordinator owns a root; restart conservatively retains unreclaimed reservations.
"""
from __future__ import annotations
import threading
import time
import uuid

from .contracts.base import ContractError
from .contracts.execution import AttemptRef,Deadline,LeaseRef,ResourceBudget
from .local_store import atomic_write,digest,read_bounded,strict_json


def now_ms():return int(time.monotonic()*1000)


class LocalOcrResources:
    def __init__(self,root,capacity: ResourceBudget,*,coordinator_ram_reserve=0):
        root.mkdir(parents=True,exist_ok=True);self.path=root/"ledger.json";self.capacity=capacity;self.lock=threading.RLock()
        self.state=strict_json(read_bounded(self.path,1_000_000),1_000_000) if self.path.exists() else {"parents":{},"active":None}
        if type(coordinator_ram_reserve) is not int or not 0<=coordinator_ram_reserve<capacity.ram_bytes:raise ContractError('INVALID_COORDINATOR_RESERVATION')
        if self.state.get('coordinator_ram_reserve',coordinator_ram_reserve)!=coordinator_ram_reserve:raise ContractError('COORDINATOR_RESERVATION_CHANGED')
        self.coordinator_ram_reserve=coordinator_ram_reserve;self.state['coordinator_ram_reserve']=coordinator_ram_reserve
    def _save(self):
        import json
        data=json.dumps(self.state,sort_keys=True,separators=(",",":")).encode()
        if len(data)>1_000_000:raise ContractError("LEDGER_CAPACITY")
        atomic_write(self.path,data,replace=True)
    def open_parent(self,key,budget: ResourceBudget,deadline: Deadline):
        with self.lock:
            if deadline.clock_id!="host-monotonic" or deadline.monotonic_ms<=now_ms():raise ContractError("PARENT_DEADLINE_EXPIRED")
            if budget.vram_bytes!=0 or budget.cpu_slots!=1 or budget.max_threads!=1:raise ContractError("CPU_SEQUENTIAL_PROFILE_REQUIRED")
            if any(getattr(budget,k)>getattr(self.capacity,k) for k in ResourceBudget.model_fields):raise ContractError("PARENT_CAPACITY_EXCEEDED")
            if budget.ram_bytes+self.coordinator_ram_reserve>self.capacity.ram_bytes:raise ContractError('AGGREGATE_RESERVATION_EXCEEDED')
            encoded={"budget":budget.model_dump(mode="json"),"deadline":deadline.model_dump(mode="json")}
            old=self.state["parents"].get(key)
            if old is not None:
                if any(old[k]!=encoded[k] for k in encoded):raise ContractError("PARENT_POLICY_CHANGED")
                return
            if len(self.state["parents"])>=128:raise ContractError("LEDGER_CAPACITY")
            self.state["parents"][key]=encoded|{"used":0,"tasks":{},"fingerprints":{},"leases":{}}
            self._save()
    def acquire(self,parent_key,task_id,source_revision,fingerprint,*,retry_transient=False) -> LeaseRef:
        with self.lock:
            parent=self.state["parents"].get(parent_key)
            if parent is None:raise ContractError("UNKNOWN_PARENT_BUDGET")
            if self.state["active"] is not None:raise ContractError("RESOURCE_BUSY")
            deadline=Deadline.model_validate(parent["deadline"])
            if deadline.monotonic_ms<=now_ms():raise ContractError("PARENT_DEADLINE_EXPIRED")
            budget=ResourceBudget.model_validate(parent["budget"])
            if parent["used"]>=budget.max_attempts:raise ContractError("PARENT_ATTEMPTS_EXHAUSTED")
            old=parent["fingerprints"].get(fingerprint)
            if old is not None and not (retry_transient and old=="TRANSIENT_FAILURE"):raise ContractError("NO_PROGRESS")
            epoch=parent["tasks"].get(task_id,0)+1;token="lease-"+uuid.uuid4().hex
            attempt=AttemptRef(task_id=task_id,attempt_id="attempt-"+uuid.uuid4().hex,epoch=epoch,lease_id=token,
                owner_id="local-ocr-coordinator",source_revision=source_revision)
            lease=LeaseRef(lease_id=attempt.lease_id,attempt=attempt,expiry=deadline,budget=budget)
            parent["used"]+=1;parent["tasks"][task_id]=epoch;parent["fingerprints"][fingerprint]="RESERVED"
            parent["leases"][token]={"lease":lease.model_dump(mode="json"),"fingerprint":fingerprint,"started":False,"cancelled":False,"released":False}
            self.state["active"]=[parent_key,token];self._save();return lease
    def _record(self,lease):
        for parent in self.state["parents"].values():
            record=parent["leases"].get(lease.lease_id.root)
            if record is not None and record["lease"]==lease.model_dump(mode="json"):return parent,record
        raise ContractError("UNKNOWN_OR_STALE_LEASE")
    def require_current(self,lease):
        with self.lock:
            _,record=self._record(lease)
            if record["released"] or record["cancelled"] or lease.expiry.monotonic_ms<=now_ms():raise ContractError("STALE_OR_CANCELLED_LEASE")
    def started(self,lease):
        with self.lock:
            self.require_current(lease);_,record=self._record(lease);record["started"]=True;self._save()
    def bind_dispatch(self,lease,sha256):
        with self.lock:
            self.require_current(lease);_,record=self._record(lease)
            if record.get("dispatch_sha256") not in (None,sha256):raise ContractError("DISPATCH_BINDING_MISMATCH")
            record["dispatch_sha256"]=sha256;self._save()
    def require_dispatch(self,lease,sha256):
        with self.lock:
            self.require_current(lease);_,record=self._record(lease)
            if record.get("dispatch_sha256")!=sha256:raise ContractError("DISPATCH_BINDING_MISMATCH")
    def cancel(self,lease):
        with self.lock:
            _,record=self._record(lease);record["cancelled"]=True;self._save()
    def finish_unstarted(self,lease):
        with self.lock:
            _,record=self._record(lease)
            if not record["started"]:
                self.finish(lease,"FAILED",active_processes=0)
    def finish(self,lease,outcome,*,active_processes):
        with self.lock:
            parent,record=self._record(lease)
            if record["released"]:return
            if record["started"] and (type(active_processes) is not int or active_processes!=0):raise ContractError("OS_RECLAIM_NOT_CONFIRMED")
            if outcome not in ("OK","FAILED","TRANSIENT_FAILURE","UNAVAILABLE","CANCELLED"):raise ContractError("UNKNOWN_OUTCOME")
            parent["fingerprints"][record["fingerprint"]]=outcome;record["released"]=True
            self.state["active"]=None;self._save()

