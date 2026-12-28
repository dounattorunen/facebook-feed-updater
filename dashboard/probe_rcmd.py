"""おすすめ枠のGA4データが取れるかだけ確かめる（数字はログに出さない）"""
import datetime as dt, json, os
from google.oauth2 import service_account
from google.analytics.data_v1beta import BetaAnalyticsDataClient
from google.analytics.data_v1beta.types import (DateRange, Dimension, Filter, FilterExpression,
    FilterExpressionList, Metric, RunReportRequest)
from google.analytics.data_v1alpha import AlphaAnalyticsDataClient
from google.analytics.data_v1alpha import types as A
from google.protobuf import duration_pb2
P = "properties/262596083"
info = json.loads(os.environ["GA4_SA_KEY"])
cred = service_account.Credentials.from_service_account_info(info, scopes=["https://www.googleapis.com/auth/analytics.readonly"])
end = dt.date.today() - dt.timedelta(days=1); start = end - dt.timedelta(days=29)
def sf(f, v): return FilterExpression(filter=Filter(field_name=f, string_filter=Filter.StringFilter(value=v)))
c = BetaAnalyticsDataClient(credentials=cred)
r = c.run_report(RunReportRequest(property=P, dimensions=[Dimension(name="customEvent:event_label"), Dimension(name="eventName")],
    metrics=[Metric(name="eventCount")], date_ranges=[DateRange(start_date=str(start), end_date=str(end))],
    dimension_filter=sf("customEvent:event_category", "rcmdjp")))
print("ラベル（イベント名）:", sorted({f"{x.dimension_values[0].value}({x.dimension_values[1].value})" for x in r.rows}))
print("行数あり:", len(r.rows) > 0)
a = AlphaAnalyticsDataClient(credentials=cred)
def step(name, ev, cat=None, within=None):
    pf = None
    if cat:
        pf = A.FunnelParameterFilterExpression(funnel_parameter_filter=A.FunnelParameterFilter(
            event_parameter_name="event_category", string_filter=A.StringFilter(value=cat)))
    s = A.FunnelStep(name=name, filter_expression=A.FunnelFilterExpression(
        funnel_event_filter=A.FunnelEventFilter(event_name=ev, funnel_parameter_filter_expression=pf)))
    if within: s.within_duration_from_prior_step = duration_pb2.Duration(seconds=within)
    return s
for vis in ["STANDARD_FUNNEL", "TRENDED_FUNNEL"]:
    req = A.RunFunnelReportRequest(property=P, date_ranges=[A.DateRange(start_date=str(start), end_date=str(end))],
        funnel=A.Funnel(is_open_funnel=False, steps=[step("rc", "click", "rcmdjp"), step("buy", "purchase", within=3600)]),
        funnel_breakdown=A.FunnelBreakdown(breakdown_dimension=A.Dimension(name="deviceCategory")),
        funnel_visualization_type=getattr(A.RunFunnelReportRequest.FunnelVisualizationType, vis))
    res = a.run_funnel_report(req)
    for nm, sub in [("table", res.funnel_table), ("viz", res.funnel_visualization)]:
        print(vis, nm, "列:", [d.name for d in sub.dimension_headers], [m.name for m in sub.metric_headers], "行数>0:", len(sub.rows) > 0)
        if sub.rows: print("  例:", [v.value for v in sub.rows[0].dimension_values])
