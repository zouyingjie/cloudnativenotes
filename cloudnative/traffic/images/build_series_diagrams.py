"""Build the routing, protection and release diagrams with the panorama style.

Run: python3 -B images/build_series_diagrams.py
Export each SVG with: sips -s format png input.svg --out output.png
"""

from build_panorama_diagrams import Figure, BLUE, TEAL, PURPLE, MUTED, LINE


def architectures():
    fig = Figure("traffic-lb-architectures-v3", 1220, "均衡架构",
                 "区别在于谁维护端点并选择实例；集中式描述职责，不代表单机部署。")
    fig.arrow([(60, 200), (130, 200)])
    fig.text(148, 209, "业务请求", 26, MUTED)
    fig.arrow([(400, 200), (470, 200)], PURPLE, dashed=True)
    fig.text(488, 209, "规则或端点信息", 26, MUTED)
    for y in [250, 535, 820]:
        fig.rect(60, y, 1480, 255, "#FAFBFD", LINE)

    fig.text(84, 311, "集中代理", 34, weight=600)
    fig.text(84, 358, "统一入口与治理", 27, MUTED)
    fig.text(84, 402, "代理需要高可用", 27, MUTED)
    fig.box(380, 330, 325, 140, "调用方", ("只需访问统一入口",), "#F0F7FB", BLUE)
    fig.box(820, 330, 270, 140, "代理集群", ("选择后端实例",), "#F0F8F6", TEAL)
    fig.box(1235, 330, 280, 140, "服务实例", ("处理业务",))
    fig.arrow([(705, 400), (820, 400)])
    fig.arrow([(1090, 400), (1235, 400)])
    fig.text(820, 292, "控制面 / 服务发现", 26, PURPLE)
    fig.arrow([(955, 301), (955, 330)], PURPLE, dashed=True)

    fig.text(84, 596, "客户端均衡", 34, weight=600)
    fig.text(84, 643, "SDK 直接选择端点", 27, MUTED)
    fig.text(84, 687, "需管理客户端差异", 27, MUTED)
    fig.box(380, 615, 420, 140, "调用方 + SDK", ("维护连接并选择实例",), "#F0F7FB", BLUE)
    fig.box(1235, 615, 280, 140, "服务实例", ("接收直接调用",))
    fig.arrow([(800, 685), (1235, 685)])
    fig.text(1017, 664, "直连端点", 27, BLUE, anchor="middle")
    fig.text(820, 577, "控制面 / 服务发现", 26, PURPLE)
    fig.arrow([(820, 586), (650, 586), (650, 615)], PURPLE, dashed=True)

    fig.text(84, 881, "本地代理", 34, weight=600)
    fig.text(84, 928, "示例：Sidecar 模式", 27, MUTED)
    fig.text(84, 972, "公共能力移出 SDK", 27, MUTED)
    fig.box(380, 900, 325, 140, "调用方", ("交给本地代理",), "#F0F7FB", BLUE)
    fig.box(820, 900, 270, 140, "本地代理", ("选择后端实例",), "#F0F8F6", TEAL)
    fig.box(1235, 900, 280, 140, "服务实例", ("处理业务",))
    fig.arrow([(705, 970), (820, 970)])
    fig.arrow([(1090, 970), (1235, 970)])
    fig.text(820, 862, "控制面下发规则与端点", 26, PURPLE)
    fig.arrow([(955, 871), (955, 900)], PURPLE, dashed=True)
    fig.text(60, 1130, "同一系统可以在公网入口使用集中代理，在服务内部使用 SDK 或网格；不必强行统一为一种方式。", 26, MUTED)
    fig.text(60, 1174, "图中省略接收侧代理等细节。控制面提供配置，不是每次业务请求都要经过的转发节点。", 26, MUTED)
    fig.save()


def protection():
    fig = Figure("traffic-protection-path-v4", 1090, "分层保护",
                 "入口限制进入速度，依赖边界限制并发与等待；如何返回结果，仍由业务语义决定。")
    fig.box(60, 285, 190, 220, "调用方", ("发送请求",), "#F0F7FB", BLUE)
    fig.box(330, 285, 240, 220, "入口网关", ("租户 / 接口", "配额与限速"), "#F0F7FB", BLUE)
    fig.box(650, 285, 260, 220, "应用服务", ("校验业务状态", "幂等与降级"), "#F0F8F6", TEAL)
    fig.box(990, 285, 280, 220, "依赖调用边界", ("并发许可", "超时 / 熔断", "受限重试"), "#F0F8F6", TEAL)
    fig.box(1350, 285, 190, 220, "下游服务", ("处理调用",), "#F5F8FB")
    for start, end in [(250, 330), (570, 650), (910, 990), (1270, 1350)]:
        fig.arrow([(start, 395), (end, 395)])
    for points in [[(450, 505), (450, 561), (280, 561), (280, 620)],
                   [(780, 505), (780, 620)],
                   [(1130, 505), (1130, 561), (1310, 561), (1310, 620)]]:
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            fig.line(x1, y1, x2, y2)
    fig.box(60, 620, 440, 280, "入口额度",
            ("超额流量尽早拒绝", "全局额度需要跨实例协调", "本地共享内存不等于全局配额", "配额依赖故障要有应急策略"), "#F0F7FB", BLUE)
    fig.box(560, 620, 440, 280, "业务结果",
            ("降级需保持结果正确", "未知结果需要查询与核对", "缓存兜底需要标明时效", "关键记录不能静默丢弃"), "#F0F8F6", TEAL)
    fig.box(1060, 620, 480, 280, "调用保护",
            ("并发限制保护资源占用", "截止时间限制无效等待", "熔断减少持续失败的尝试", "隔离让其他功能仍可运行"), "#F0F8F6", TEAL)
    fig.line(60, 964, 1540, 964)
    fig.text(60, 1012, "恢复顺序：有限探测 → 确认依赖容量 → 逐步放量。新请求、重试与积压补偿共同占用容量。", 26, MUTED)
    fig.text(60, 1055, "调用保护可以位于 SDK 或代理；图中表示职责边界，不要求增加一个独立网关。", 26, MUTED)
    fig.save()


def lanes():
    fig = Figure("traffic-release-lanes-v4", 1160, "版本泳道",
                 "入口可信分组，沿调用链传播上下文；真实灰度与影子验证必须有不同的副作用边界。")
    fig.box(60, 240, 290, 250, "可信入口",
            ("认证后确定分组", "清理伪造标记", "选择版本 / 泳道"), "#F0F7FB", BLUE)
    fig.box(480, 255, 280, 160, "服务 A v1", ("稳定版本", "返回真实业务结果"), "#F0F7FB", BLUE)
    fig.box(860, 255, 280, 160, "服务 B v1", ("生产依赖",), "#F0F7FB", BLUE)
    fig.box(1240, 255, 300, 160, "服务 C v1", ("生产依赖",), "#F0F7FB", BLUE)
    fig.arrow([(350, 335), (480, 335)])
    fig.text(415, 313, "稳定组", 25, BLUE, anchor="middle")
    fig.arrow([(760, 335), (860, 335)])
    fig.arrow([(800, 335), (800, 215), (1390, 215), (1390, 255)])

    fig.box(480, 550, 280, 160, "服务 A v2", ("真实灰度", "返回真实业务结果"), "#F0F8F6", TEAL)
    fig.box(860, 550, 280, 160, "服务 B v2", ("指定版本依赖", "缺失时不能盲目回落"), "#F0F8F6", TEAL)
    fig.box(1240, 550, 300, 160, "服务 C v1", ("共享稳定依赖", "需明确验证兼容"), "#F0F8F6", TEAL)
    fig.arrow([(240, 490), (240, 630), (480, 630)], TEAL)
    fig.text(278, 608, "灰度用户", 27, TEAL)
    fig.arrow([(760, 630), (860, 630)], TEAL)
    fig.arrow([(800, 630), (800, 500), (1390, 500), (1390, 550)], TEAL)
    fig.text(480, 770, "逐跳识别同一发布上下文；消息和后台任务也需要显式关联，不能只靠入口 Header。", 25, MUTED)

    fig.box(480, 840, 280, 160, "服务 A 影子版", ("不向用户返回结果", "单独采集验证数据"), "#F6F2FA", PURPLE)
    fig.box(860, 840, 280, 160, "沙箱 / 模拟依赖", ("不执行真实副作用",), "#F6F2FA", PURPLE)
    fig.box(1240, 840, 300, 160, "影子资源", ("DB / Cache / MQ", "外部副作用被阻断"), "#F6F2FA", PURPLE)
    fig.arrow([(110, 490), (110, 920), (480, 920)], PURPLE, dashed=True)
    fig.text(230, 897, "采样副本", 27, PURPLE)
    fig.arrow([(760, 920), (860, 920)], PURPLE, dashed=True)
    fig.arrow([(800, 920), (800, 810), (1390, 810), (1390, 840)], PURPLE, dashed=True)
    fig.line(60, 1060, 1540, 1060)
    fig.text(60, 1105, "实线表示真实业务路径，虚线表示影子验证路径。本图描述版本关系，不表示实际实例数量。", 26, MUTED)
    fig.text(60, 1144, "镜像也会消耗生产资源，需要采样、限速和隔离；颜色标记本身不能阻止真实写入。", 25, MUTED)
    fig.save()


def draining():
    fig = Figure("traffic-draining-flow-v3", 1190, "摘流排空",
                 "计划下线需要分别处理新增分配与在途工作；配置更新、连接结束和进程退出不是同一个时刻。")
    items = [
        (60, 320, "接替就绪", ("确认接替版本容量", "验证接口与数据兼容")),
        (450, 320, "撤销路由", ("停止新增分配", "核对数据面实际生效")),
        (840, 320, "处理在途", ("完成或取消已有工作", "协调长连接结束")),
        (1230, 310, "退出进程", ("释放旧实例资源", "保留必要回滚余量")),
    ]
    for x, width, title, notes in items:
        fig.box(x, 265, width, 235, title, notes, "#F0F7FB", BLUE)
    for start, end in [(380, 450), (770, 840), (1160, 1230)]:
        fig.arrow([(start, 383), (end, 383)])
    fig.text(60, 557, "这是计划下线的协调目标，不是 Kubernetes 自动保证的严格执行顺序。", 28, MUTED)
    fig.line(60, 610, 1540, 610)
    fig.text(60, 667, "Kubernetes 终止时，两条路径并行推进，没有全局摘流确认屏障。", 30, weight=600)
    fig.text(60, 796, "端点路径", 32, PURPLE, 600)
    fig.box(390, 723, 450, 155, "更新端点状态", ("标记 terminating", "更新常规就绪状态"), "#F6F2FA", PURPLE)
    fig.box(1020, 723, 520, 155, "数据面逐步收敛", ("代理、客户端异步观察变化", "实际停止分配的时刻可能不同"), "#F6F2FA", PURPLE)
    fig.arrow([(840, 801), (1020, 801)], PURPLE, dashed=True)
    fig.text(60, 1008, "进程路径", 32, TEAL, 600)
    fig.box(390, 946, 1150, 137, "preStop（如有） → TERM → 应用排空 / 退出",
            ("这些动作使用同一份终止宽限期；超时后仍在运行的容器可能被强制终止。",), "#F0F8F6", TEAL)
    fig.text(60, 1148, "HTTP/2、WebSocket 与流式 RPC 还需协议或应用配合；已运行的流不会随路由变更自动迁移。", 26, MUTED)
    fig.save()


if __name__ == "__main__":
    architectures()
    protection()
    lanes()
    draining()
