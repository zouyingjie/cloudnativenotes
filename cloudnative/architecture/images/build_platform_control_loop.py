#!/usr/bin/env python3
"""Generate the platform runtime control loop diagram (standard flat style)."""
from pathlib import Path
from html import escape

lines = []
lines.append('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 640" width="960" height="640" role="img" aria-labelledby="title desc">')
lines.append('<title id="title">平台运行闭环</title>')
lines.append('<desc id="desc">观测、决策、执行、验证依次组成闭环。服务目录和变更记录为决策提供上下文。验证异常时停止、回退或转人工处理。</desc>')
lines.append('<defs><marker id="arrow" markerWidth="10" markerHeight="7" refX="9" refY="3.5" orient="auto"><polygon points="0 0,10 3.5,0 7" fill="#2563eb"/></marker></defs>')
lines.append('<style>text{font-family:"Helvetica Neue",Arial,"PingFang SC","Microsoft YaHei",sans-serif;fill:#111827}.heading{font-size:24px;font-weight:600}.body{font-size:19px;fill:#6b7280}.route{stroke:#2563eb;stroke-width:2;fill:none;marker-end:url(#arrow)}</style>')
lines.append('<rect width="960" height="640" fill="#ffffff"/>')
lines.append('<text x="480" y="52" text-anchor="middle" class="heading">从运行状态出发，而不是只把服务部署起来</text>')
# Clockwise routes stay entirely within dedicated gutters.
for d in ['M 408,182 H 552', 'M 732,264 V 376', 'M 552,458 H 408', 'M 228,376 V 264']:
    lines.append(f'<path d="{d}" class="route"/>')
for x, y, label in [(480,166,'状态输入'), (790,325,'有界操作'), (480,442,'检查结果'), (171,325,'持续反馈')]:
    lines.append(f'<text x="{x}" y="{y}" text-anchor="middle" class="body">{label}</text>')
nodes = [
    (48,100,'01 观测','#eff6ff','#bfdbfe',['业务成功率、延迟和积压','应用 / 中间件 / 基础设施状态']),
    (552,100,'02 决策','#faf5ff','#e9d5ff',['服务目录、依赖和最近变更','SLO、容量上限及风险策略']),
    (552,376,'03 执行','#f0fdf4','#bbf7d0',['资源：副本、节点和放置','数据：复制、切换和恢复','流量：限流、灰度和导流']),
    (48,376,'04 验证','#fff7ed','#fed7aa',['成功：进入下一轮观测','异常：停止、回退或转人工']),
]
for x,y,title,fill,stroke,body in nodes:
    lines.append(f'<rect x="{x}" y="{y}" width="360" height="164" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>')
    lines.append(f'<text x="{x+24}" y="{y+38}" class="heading">{escape(title)}</text>')
    for i, text in enumerate(body):
        lines.append(f'<text x="{x+24}" y="{y+76+i*28}" class="body">{escape(text)}</text>')
lines.append('<text x="480" y="590" text-anchor="middle" class="body">安全边界：超时与重试上限 · 幂等执行 · 冷却时间 · 人工审批</text>')
lines.append('</svg>')
Path(__file__).with_name('platform-control-loop.svg').write_text('\n'.join(lines) + '\n')
