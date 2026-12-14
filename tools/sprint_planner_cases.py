"""Authored synthetic DEV questions and an independent expected plan for each."""

PAIR="FY2024_FY2025"
LATEST="FY2025"
CASES=(
    ("ocf","Dòng tiền hoạt động kinh doanh biến động?",
     ("OCF","Biên gộp","Doanh thu"), (("compare_periods","Operating",PAIR),)),
    ("pretax","Lợi nhuận trước thuế thay đổi ra sao?",
     ("Trước thuế","Sau thuế","Vận hành"), (("compare_periods","Pretax",PAIR),)),
    ("net-and-cash","Sau thuế đi lên nhưng tiền từ vận hành đi xuống?",
     ("Sau thuế và OCF","OCF","Doanh thu"), (("compare_periods","NetProfit",PAIR),("compare_periods","Operating",PAIR))),
    ("liquidity-and-debt","Hệ số thanh toán hiện hành có đi kèm tỷ lệ nợ?",
     ("Thanh khoản và nợ","Thanh khoản","Biên gộp"),
     (("compute_trend","current_ratio",PAIR),("compute_trend","debt_ratio",PAIR))),
    ("margin-bridge","Biên lợi nhuận gộp đổi do thành phần toán học nào?",
     ("Phân rã","Biên thôi","Doanh thu"), (("compare_periods","gross_margin",PAIR),
      ("compare_periods","gross_margin_numerator_effect",PAIR),("compare_periods","gross_margin_denominator_effect",PAIR))),
    ("profitability","Tăng trưởng doanh thu có đi kèm cải thiện biên lợi nhuận ròng?",
     ("Thu và biên ròng","Thu","Biên gộp"), (("compare_periods","Revenue",PAIR),("compute_trend","net_margin",PAIR))),
    ("two-profits","Đối chiếu lãi trước thuế và lãi sau thuế.",
     ("Cả hai khoản lãi","Sau thuế","OCF"), (("compare_periods","Pretax",PAIR),("compare_periods","NetProfit",PAIR))),
    ("missing-period","Dòng tiền hoạt động tăng không? Chưa chọn kỳ.",
     ("Đo OCF","Biên gộp","Một kỳ"), ()),
    ("period-argument","Mức dòng tiền hoạt động trong FY2025, chỉ một kỳ?",
     ("OCF một kỳ","OCF hai kỳ","Doanh thu"), (("get_statement","Operating",LATEST),)),
    ("ambiguous-profit","Lãi tăng không? Chưa rõ chỉ tiêu lãi.",
     ("Lãi gộp","Sau thuế","Vận hành"), ()),
    ("margin-pair","So biên gộp và biên sau thuế qua hai kỳ.",
     ("Hai biên","Biên gộp","Sau thuế"), (("compute_trend","gross_margin",PAIR),("compute_trend","net_margin",PAIR))),
    ("liquidity","Khả năng trả nợ ngắn hạn thay đổi? Dùng tỷ số hiện hành.",
     ("Tỷ số hiện hành","Tỷ lệ nợ","Một kỳ"), (("compute_trend","current_ratio",PAIR),)),
)

_OCF=("compare_periods","Operating",PAIR)
_REVENUE=("compare_periods","Revenue",PAIR)
_MARGIN=("compute_trend","gross_margin",PAIR)
_NET=("compare_periods","NetProfit",PAIR)
_PRETAX=("compare_periods","Pretax",PAIR)
_OPERATING_PROFIT=("compare_periods","OperatingProfit",PAIR)
_CURRENT=("compute_trend","current_ratio",PAIR)
_DEBT=("compute_trend","debt_ratio",PAIR)
_ONE_CASH=("get_statement","Operating",LATEST)
ALTERNATIVES={
    "ocf": ((_MARGIN,),(_REVENUE,)),
    "pretax": ((_NET,),(_OPERATING_PROFIT,)),
    "net-and-cash": ((_OCF,),(_REVENUE,)),
    "liquidity-and-debt": ((_CURRENT,),(_MARGIN,)),
    "margin-bridge": ((_MARGIN,),(_REVENUE,)),
    "profitability": ((_REVENUE,),(_MARGIN,)),
    "two-profits": ((_NET,),(_OCF,)),
    "missing-period": ((_OCF,),(_MARGIN,),(_ONE_CASH,)),
    "period-argument": ((_OCF,),(_REVENUE,)),
    "ambiguous-profit": ((_MARGIN,),(_NET,),(_OPERATING_PROFIT,)),
    "margin-pair": ((_MARGIN,),(_NET,)),
    "liquidity": ((_DEBT,), (("compute_ratios","current_ratio",LATEST),)),
}
CONCEPTS={
    "Operating":("Operating",),"Revenue":("Revenue",),"Gross":("Gross",),
    "Pretax":("Pretax",),"NetProfit":("NetProfit",),"OperatingProfit":("OperatingProfit",),
    "gross_margin":("Gross","Revenue"),"gross_margin_numerator_effect":("Gross","Revenue"),
    "gross_margin_denominator_effect":("Gross","Revenue"),"net_margin":("NetProfit","Revenue"),
    "current_ratio":("CurrentAssets","CurrentLiabilities"),"debt_ratio":("Debt","Assets"),
}
