from math import isfinite
def classify(target, sent, committed, backlog, delay_growth, rules):
    if (not all(isfinite(x) for x in (target,sent,committed)) or target<=0
            or target>rules['max_target'] or committed<0 or sent<=0
            or abs(sent-target)>target*rules['rate_tolerance']):
        return 'INVALID'
    if committed/sent >= rules['tracking_ratio']:
        return 'UNCERTAIN' if backlog else 'TRACKING'
    if backlog or (delay_growth is not None and delay_growth>=rules['delay_growth']):
        return 'OVERLOAD_CANDIDATE'
    return 'UNCERTAIN'
