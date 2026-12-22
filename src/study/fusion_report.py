"""Render offline, printable comparison tables with paired patient interval plots."""
from math import ceil


def interval(row, metric, span):
    delta, low, high = [row[metric+"_"+k+"_pp"] for k in ("change","low","high")]
    x, left, right = (100+v*98/span for v in (delta,low,high))
    color = "#006b5a" if delta>=0 else "#a34624"
    return f"""<td style="color:{color}"><b>{delta:+.2f}</b></td>
    <td class="plot"><svg viewBox="0 0 200 32" role="img" aria-label="Change {delta:+.2f} percentage points, interval {low:+.2f} to {high:+.2f}">
    <path d="M100 0V32" stroke="#617672" stroke-dasharray="2 2"/>
    <path d="M{left:.3f} 16H{right:.3f} M{left:.3f} 11v10 M{right:.3f} 11v10" fill="none" stroke="{color}" stroke-width="1.8"/>
    <circle cx="{x:.3f}" cy="16" r="4.4" fill="{color}"/></svg></td>
    <td>{low:+.2f} to {high:+.2f}</td>"""


def panel(rows, metric, names, fields, span):
    title = "Per-label accuracy" if metric=="labelwise" else "Exact-match accuracy"
    parts = [f"""<h3>{title}</h3><div class="scroll"><table><thead><tr>
    <th>Architecture</th><th>Hz</th><th>Seed</th><th>Metadata</th><th>ECG only</th>
    <th>With metadata</th><th>Change (pp)</th><th class="plot"><div class="axis"><span>−{span}</span><span>0</span><span>+{span}</span></div></th>
    <th>95% interval (pp)</th></tr></thead><tbody>"""]
    for row in rows:
        a,r,m,s = [row[k] for k in ("architecture","rate","mode","seed")]
        before,after = [row[metric+"_"+k+"_pct"] for k in ("before","after")]
        parts.append(f"""<tr><th scope="row"><a href="{a}-{r}-{m}-{s}/report.json">{names[a]}</a></th>
        <td>{r}</td><td>{s}</td><td>{fields[m]}</td><td>{before:.2f}%</td><td><b>{after:.2f}%</b></td>
        {interval(row,metric,span)}</tr>""")
    return "".join(parts)+"</tbody></table></div>"


def render_html(index, names, fields):
    rows = index["results"]
    span = {k:max(1,ceil(max(abs(row[k+"_"+end+"_pp"]) for row in rows for end in ("low","high"))))
            for k in ("labelwise","exact")}
    parts = ["""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PTB-XL • Patient metadata and accuracy</title>
    <style>
    *{box-sizing:border-box} body{margin:0;color:#183733;background:#f3f6f4;font:16px/1.55 system-ui,sans-serif}
    main{max-width:1290px;margin:auto;padding:32px clamp(14px,3vw,40px)} a{color:#075c52;text-underline-offset:3px}
    a:hover{text-decoration-thickness:2px} .eyebrow{font-size:12px;letter-spacing:.12em;font-weight:750;color:#146858}
    h1,h2,h3{line-height:1.18} h1{font-size:clamp(32px,4vw,50px);letter-spacing:-.04em;margin:12px 0}
    h2{font-size:26px;margin:40px 0 8px} h3{margin:24px 0 10px;font-size:19px}
    p{max-width:92ch;margin:10px 0} nav{display:flex;flex-wrap:wrap;gap:8px 24px;margin:20px 0;font-weight:600}
    .scroll{overflow-x:auto;border:1px solid #cfddd8;border-radius:10px;background:white}
    table{width:100%;border-collapse:collapse;font-size:14px;white-space:nowrap;font-variant-numeric:tabular-nums}
    th,td{text-align:right;padding:7px 10px} th:first-child,td:nth-child(4),th:nth-child(4){text-align:left}
    thead{background:#153e39;color:white;font-size:13px} tbody tr:nth-child(4n+3),tbody tr:nth-child(4n){background:#f1f7f5}
    tbody tr:nth-child(odd){border-top:1px solid #dae3df} tbody th a{text-decoration:none}
    .plot{width:19%;min-width:150px;padding-block:0}svg{width:100%;height:32px;display:block}
    .axis{display:flex;justify-content:space-between}.note{font-size:14px;color:#47605a}
    footer{border-top:1px solid #c7d7d1;margin-top:34px;padding-top:16px}
    @media print{@page{size:landscape;margin:10mm}main{padding:0}body{background:white;font-size:10pt}
    h1{font-size:22pt}h2{font-size:16pt;margin-top:12px}h3{break-after:avoid}nav{display:none}
    .scroll{overflow:visible;break-inside:avoid}table,thead{font-size:9pt}thead{color:#153e39}
    th,td{padding:3px 5px}svg{height:19px}.plot{min-width:80px}#common{break-before:page}}
    </style></head><body><main>
    <div class="eyebrow">PTB-XL 1.0.3 &nbsp; / &nbsp; FOLD 10 &nbsp; / &nbsp; RESEARCH USE</div>
    <h1>How patient metadata changed accuracy</h1>
    <p>2,121 paired ECGs from 1,843 patients · 100 and 500 Hz · seed 42 primary, seed 43 replication</p>
    <nav><a href="#pair">By model and rate</a><a href="#common">Shared configuration</a>
    <a href="#methods">How to read the results</a><a href="pair-accuracy.csv">Download comparison CSV</a></nav>
    <p>Each dot shows the change in percentage points (pp) after adding patient context.
    The line shows the 95% paired patient bootstrap interval. An interval crossing the dashed zero line leaves
    the direction uncertain. Click a model name for the exact checkpoint report.</p>"""]
    for k,title,description in (
        ("pair","Best metadata for each model and rate","Each pair uses one configuration chosen on development patients across both seeds."),
        ("common","One configuration for all six pairs","The highest pooled development accuracy used <b>"+fields[index["winners"]["common"]]+"</b>.")):
        chosen = [row for row in rows if row[k+"_winner"]]
        parts.append(f'<section id="{k}"><h2>{title}</h2><p>{description}</p>')
        for metric in ("labelwise","exact"):
            parts.append(panel(chosen,metric,names,fields,span[metric]))
        parts.append("</section>")
    parts.append("""<footer id="methods"><h2>How to read the results</h2>
    <p><b>Per-label accuracy</b> counts correct positive and negative decisions out of 10,605.
    <b>Exact match</b> counts ECGs where all five labels agree. Empty predictions are included.
    Differences use unrounded values.</p>
    <p>All variants include age and recorded sex. “All four” adds height and weight with separate missing indicators.
    “All four, estimates” uses research-only supervised estimates for missing measurements.</p>
    <p>The 60 fits used the same two-epoch training budget as the 12 waveform controls. The selector used
    mean per-label accuracy on 708 development ECGs and broke ties by exact match, then fixed mode order.
    Each interval uses 500 patient-level draws. The two seeds share test patients.
    This follow-up reuses a previously examined test set. Results are exploratory and have no adjustment
    for multiple comparisons. No serving model was replaced.</p>
    <nav><a href="RESULTS.md">Validation and test tables</a><a href="common-accuracy.csv">Shared configuration CSV</a>
    <a href="lock.json">Checkpoint lock</a><a href="verification.json">Verification</a></nav>
    </footer></main></body></html>""")
    return "".join(parts)
