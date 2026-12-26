"""Build the cache-path and traffic-shaping figures for the revised series.

Run: python3 -B images/build_traffic_revision_diagrams.py
Export: sips -s format png input.svg --out output.png
The existing figure sources and earlier exports are left intact.
"""

from build_panorama_diagrams import Figure, BLUE, TEAL, PURPLE, MUTED, LINE


def cache_path():
    fig = Figure(
        "traffic-request-path-v5", 1390, "多级分流",
        "以读取请求为例：能在当前层完成的及时返回，需要继续处理的部分才进入下一层。",
    )
    fig.arrow([(60, 208), (130, 208)], BLUE)
    fig.text(150, 217, "业务请求（响应沿调用链返回）", 26, MUTED)
    fig.arrow([(910, 208), (980, 208)], PURPLE, dashed=True)
    fig.text(1000, 217, "寻址 / 配置，不转发业务请求", 26, MUTED)

    fig.box(60, 260, 360, 112, "DNS 解析器",
            ("需要解析时返回入口地址",), "#F6F2FA", PURPLE)
    fig.box(1160, 260, 380, 112, "控制器 / 服务发现",
            ("下发路由与可用端点",), "#F6F2FA", PURPLE)
    fig.arrow([(180, 460), (180, 372)], PURPLE, dashed=True)
    fig.arrow([(300, 372), (300, 460)], PURPLE, dashed=True)
    fig.text(120, 423, "查询", 24, PURPLE)
    fig.text(320, 423, "地址", 24, PURPLE)
    fig.arrow([(1350, 372), (1350, 460)], PURPLE, dashed=True)
    fig.text(1374, 423, "规则 / 端点", 24, PURPLE)

    fig.box(60, 460, 360, 195, "浏览器与本地缓存",
            ("检查响应能否直接复用", "需要联网时解析、建连"), "#F0F7FB", BLUE)
    fig.box(610, 460, 380, 195, "边缘入口",
            ("CDN 缓存 / WAF / TLS", "处理需到达边缘的请求"), "#F0F7FB", BLUE)
    fig.box(1160, 460, 380, 195, "源站入口",
            ("四层 LB / 七层网关", "选择目标服务与实例"), "#F0F7FB", BLUE)
    fig.arrow([(420, 556), (610, 556)])
    fig.text(515, 531, "需访问网络", 25, BLUE, anchor="middle")
    fig.arrow([(990, 556), (1160, 556)])
    fig.text(1075, 531, "需回源", 25, BLUE, anchor="middle")

    fig.box(60, 755, 360, 120, "本地完成",
            ("无需本次网络访问",), "#F0F8F6", TEAL)
    fig.box(610, 755, 380, 120, "边缘完成",
            ("缓存命中，无需回源",), "#F0F8F6", TEAL)
    for x in (240, 800):
        fig.arrow([(x, 655), (x, 755)], TEAL)
        fig.text(x + 22, 710, "命中", 25, TEAL)
    fig.box(1160, 755, 380, 160, "应用实例",
            ("校验请求，执行业务", "先查询所需业务数据"), "#F0F7FB", BLUE)
    fig.arrow([(1350, 655), (1350, 755)])

    fig.box(1160, 1035, 380, 160, "服务端缓存",
            ("进程内 / 共享缓存", "应用按业务语义使用"), "#F0F7FB", BLUE)
    fig.arrow([(1350, 915), (1350, 1035)])
    fig.text(1372, 980, "查询", 25, BLUE)
    fig.box(610, 1035, 380, 160, "组装应用响应",
            ("复用业务数据", "减少后端查询"), "#F0F8F6", TEAL)
    fig.arrow([(1160, 1115), (990, 1115)], TEAL)
    fig.text(1075, 1090, "命中", 25, TEAL, anchor="middle")
    fig.box(60, 1035, 360, 160, "数据源",
            ("查询缺失的业务数据", "结果按策略回填缓存"))
    fig.arrow([(1350, 1195), (1350, 1250), (240, 1250), (240, 1195)])
    fig.text(720, 1286, "缓存未命中，由应用查询数据源；缓存组件不负责代理全部业务访问", 25, BLUE,
             anchor="middle")
    fig.line(60, 1315, 1540, 1315)
    fig.text(60, 1360, "图示为逻辑职责。缓存验证仍需联网；写入及其他依赖按业务需要访问，缓存回填和响应路径从略。", 25, MUTED)
    fig.save()


def shaping():
    fig = Figure(
        "traffic-shaping-behavior-v1", 1530, "同一批请求，三种放行方式",
        "示意条件：5 个请求同时到达，目标 10 次/秒；控制器空闲，首个可立即通过，不计处理时间。",
    )
    red = "#B44848"
    amber = "#9A6324"
    x0, step = 535, 210
    for index, y in enumerate((280, 560, 840)):
        fig.rect(60, y - 70, 1480, 246, "#FAFBFD", LINE)
        fig.arrow([(x0 - 40, y + 93), (1460, y + 93)], MUTED, width=2)
        for tick in range(5):
            x = x0 + tick * step
            fig.line(x, y + 88, x, y + 101, MUTED)
            fig.text(x, y + 139, f"{tick * 100} ms", 23, MUTED, anchor="middle")
        if index == 0:
            fig.text(84, y - 8, "直接拒绝超额请求", 31, BLUE, 600)
            fig.text(84, y + 36, "不排队，也不允许突发", 26, MUTED)
            fig.text(84, y + 76, "最小放行间隔 100 ms", 26, MUTED)
            fig.rect(x0 - 21, y + 28, 42, 55, BLUE, radius=6)
            fig.text(x0, y + 63, "1", 27, "#FFFFFF", 600, "middle")
            fig.text(805, y + 39, "其余 4 个立即拒绝", 30, red, 600)
        elif index == 1:
            fig.text(84, y - 8, "允许短时突发", 31, amber, 600)
            fig.text(84, y + 36, "令牌桶容量 5，且已满", 26, MUTED)
            fig.text(84, y + 76, "令牌按 10 个/秒补充", 26, MUTED)
            for n in range(5):
                fig.rect(x0 - 22, y + 69 - n * 23, 44, 17, amber, radius=3)
            fig.text(805, y + 39, "5 个在 t = 0 一起通过", 30, amber, 600)
        else:
            fig.text(84, y - 8, "匀速排队放行", 31, TEAL, 600)
            fig.text(84, y + 36, "每隔 100 ms 放行一个", 26, MUTED)
            fig.text(84, y + 76, "等待必须有时间上限", 26, MUTED)
            for n in range(5):
                x = x0 + n * step
                fig.rect(x - 21, y + 28, 42, 55, TEAL, radius=6)
                fig.text(x, y + 63, str(n + 1), 27, "#FFFFFF", 600, "middle")

    fig.text(60, 1063, "若最多等待 250 ms，匀速队列中的第 4、5 个请求无法按时开始，应拒绝或改走其他处理路径。", 26, MUTED)
    fig.text(60, 1105, "这是行为对比，不是具体组件的边界测试；还需为业务处理与响应保留预算，并限制排队容量。", 26, MUTED)
    fig.line(60, 1145, 1540, 1145)
    fig.text(60, 1200, "预热控制的是另一件事：逐步提高可接纳的速率", 31, PURPLE, 600)
    fig.text(60, 1250, "新实例先承接较小负载，再逐步提高阈值。", 27, MUTED)
    fig.text(60, 1295, "阈值上升不等于请求均匀到达，也不会自动完成缓存预加载。", 27, MUTED)
    fig.arrow([(980, 1380), (1490, 1380)], MUTED, width=2)
    fig.arrow([(980, 1380), (980, 1210)], MUTED, width=2)
    fig.arrow([(985, 1350), (1110, 1330), (1220, 1280), (1360, 1238), (1475, 1238)], PURPLE)
    fig.text(1055, 1425, "时间", 25, MUTED)
    fig.text(1000, 1200, "允许速率（示意）", 25, PURPLE)
    fig.text(60, 1469, "实际曲线由组件与配置决定；扩容、恢复和积压补偿时也要让总放行量符合下游容量。", 25, MUTED)
    fig.save()


if __name__ == "__main__":
    cache_path()
    shaping()
