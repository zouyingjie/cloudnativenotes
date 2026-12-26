"""Build the editable SVG diagrams used by the traffic panorama chapter."""

from math import atan2, cos, degrees, sin
from pathlib import Path
import xml.etree.ElementTree as ET


OUT = Path(__file__).resolve().parent
NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", NS)
INK = "#172B45"
MUTED = "#52657C"
LINE = "#CFD9E4"
BLUE = "#2264AD"
TEAL = "#147C78"
PURPLE = "#766294"
FONT = "PingFang SC, Noto Sans CJK SC, Microsoft YaHei, sans-serif"


class Figure:
    def __init__(self, name, height, title, subtitle):
        self.name = name
        self.root = ET.Element(f"{{{NS}}}svg", {
            "width": "1600", "height": str(height),
            "viewBox": f"0 0 1600 {height}", "role": "img",
            "aria-labelledby": "title description",
        })
        self.add("title", {"id": "title"}, title)
        self.add("desc", {"id": "description"}, subtitle)
        self.rect(0, 0, 1600, height, "#FFFFFF", radius=0)
        self.rect(60, 54, 7, 47, TEAL, radius=2)
        self.text(86, 94, title, 42, weight=600)
        self.text(60, 147, subtitle, 27, color=MUTED)

    def add(self, tag, attrs, text=None):
        element = ET.SubElement(self.root, f"{{{NS}}}{tag}", {
            key.replace("_", "-"): str(value) for key, value in attrs.items()
        })
        element.text = text
        return element

    def rect(self, x, y, w, h, fill="#F5F8FB", stroke="none", radius=14):
        return self.add("rect", {
            "x": x, "y": y, "width": w, "height": h,
            "rx": radius, "fill": fill, "stroke": stroke, "stroke_width": 2,
        })

    def text(self, x, y, text, size=28, color=INK, weight=400, anchor="start", **attrs):
        return self.add("text", {
            "x": x, "y": y, "fill": color, "font_size": size,
            "font_family": FONT, "font_weight": weight,
            "text_anchor": anchor, **attrs,
        }, text)

    def line(self, x1, y1, x2, y2, color=LINE, width=2, dashed=False):
        attrs = {"x1": x1, "y1": y1, "x2": x2, "y2": y2,
                 "stroke": color, "stroke_width": width}
        if dashed:
            attrs["stroke_dasharray"] = "9 7"
        return self.add("line", attrs)

    def arrow(self, points, color=BLUE, dashed=False, width=3):
        attrs = {"points": " ".join(f"{x},{y}" for x, y in points),
                 "fill": "none", "stroke": color, "stroke_width": width,
                 "stroke_linejoin": "round"}
        if dashed:
            attrs["stroke_dasharray"] = "9 7"
        self.add("polyline", attrs)
        x, y = points[-1]
        px, py = points[-2]
        angle = atan2(y - py, x - px)
        # Explicit triangles also render reliably in macOS SVG-to-PNG exports.
        tip = [(x, y)]
        for sign in (1, -1):
            tip.append((x - 14 * cos(angle) + sign * 6 * sin(angle),
                        y - 14 * sin(angle) - sign * 6 * cos(angle)))
        self.add("polygon", {"points": " ".join(f"{a:.2f},{b:.2f}" for a, b in tip),
                             "fill": color})

    def box(self, x, y, w, h, title, lines=(), fill="#F5F8FB", color=INK):
        self.rect(x, y, w, h, fill, LINE)
        self.text(x + 24, y + 46, title, 31, color, 600)
        for index, line in enumerate(lines):
            self.text(x + 24, y + 88 + 36 * index, line, 26, MUTED)

    def save(self):
        ET.indent(self.root)
        ET.ElementTree(self.root).write(OUT / f"{self.name}.svg", encoding="utf-8",
                                       xml_declaration=True)


def dns():
    fig = Figure("traffic-dns-resolution-v4", 1040, "域名解析",
                 "缓存未命中时，递归解析器逐级寻找答案；各级服务器返回答案或委派信息。")
    fig.box(60, 448, 320, 216, "客户端",
            ("浏览器与本机解析模块", "查询 www.example.com", "本地无可用缓存"))
    fig.rect(600, 208, 370, 655, "#F0F7FB", LINE)
    fig.text(626, 255, "递归解析器", 34, BLUE, 600)
    fig.text(626, 294, "负责查询，并缓存结果", 26, MUTED)
    fig.line(625, 326, 945, 326)
    for top, step, title, detail in [
        (360, "1", "寻找顶级域", "向根服务器查询"),
        (510, "2", "寻找权威服务器", "向 .com 服务器查询"),
        (710, "3", "取得地址记录", "向权威服务器查询"),
    ]:
        fig.rect(627, top - 25, 36, 36, BLUE, radius=6)
        fig.text(645, top + 2, step, 25, "#FFFFFF", 600, "middle")
        fig.text(680, top + 2, title, 29, weight=600)
        fig.text(680, top + 41, detail, 25, MUTED)
    fig.box(1230, 230, 310, 155, "根域名服务器",
            (".（根区）",), fill="#FAFBFD")
    fig.box(1230, 445, 310, 155, "顶级域服务器",
            (".com",), fill="#FAFBFD")
    fig.box(1230, 660, 310, 170, "权威域名服务器",
            ("example.com", "持有目标地址记录"), fill="#FAFBFD")
    for y, answer in [(270, ".com 委派"), (485, "example.com 委派"),
                      (700, "A 记录 + TTL")]:
        fig.arrow([(970, y), (1230, y)])
        fig.text(1100, y - 14, "查询", 25, BLUE, anchor="middle")
        fig.arrow([(1230, y + 77), (970, y + 77)], TEAL)
        fig.text(1100, y + 63, answer, 24, TEAL, anchor="middle")
    fig.arrow([(380, 510), (600, 510)])
    fig.text(490, 490, "请求解析", 27, BLUE, anchor="middle")
    fig.arrow([(600, 610), (380, 610)], TEAL)
    fig.text(490, 590, "返回地址", 27, TEAL, anchor="middle")
    fig.line(60, 917, 1540, 917)
    fig.text(60, 965, "命中任一级相关缓存即可缩短查询路径；本图省略转发器、CNAME 与额外的子域委派。", 26, MUTED)
    fig.save()


def httpdns():
    fig = Figure("traffic-httpdns-path-v4", 930, "直连解析",
                 "HTTPDNS 只提供解析结果；拿到地址后，仍由应用与目标服务建立业务连接。")
    fig.box(60, 245, 440, 510, "App / HTTPDNS SDK", (), "#F0F7FB", BLUE)
    fig.text(84, 364, "查询 www.example.com", 27)
    fig.text(84, 412, "维护解析缓存与失败回退", 27, MUTED)
    fig.line(84, 475, 476, 475)
    fig.text(84, 532, "根据返回的 IP 发起连接", 27, weight=600)
    fig.text(84, 580, "业务域名保持不变", 27, MUTED)
    fig.box(1060, 245, 480, 195, "HTTPDNS 服务",
            ("通过 HTTPS API 接收查询", "返回 IP 列表及 TTL"), "#F6F2FA", PURPLE)
    fig.box(1060, 575, 480, 180, "目标服务 / 边缘入口",
            ("接收 HTTPS 业务请求", "不经由 HTTPDNS 转发"), "#F0F8F6", TEAL)
    fig.arrow([(500, 300), (1060, 300)], PURPLE, dashed=True)
    fig.text(780, 281, "1  HTTPS 查询域名", 28, PURPLE, anchor="middle")
    fig.arrow([(1060, 396), (500, 396)], PURPLE, dashed=True)
    fig.text(780, 377, "2  返回 IP 列表 + TTL", 28, PURPLE, anchor="middle")
    fig.arrow([(500, 622), (1060, 622)], BLUE)
    fig.text(780, 603, "3  连接目标 IP，发送请求", 28, BLUE, anchor="middle")
    fig.arrow([(1060, 719), (500, 719)], TEAL)
    fig.text(780, 700, "4  返回业务响应", 28, TEAL, anchor="middle")
    fig.line(60, 809, 1540, 809)
    fig.text(60, 855, "连接目标是 IP，HTTP Host / :authority、TLS SNI 与证书主机名校验仍使用原域名。", 26, MUTED)
    fig.text(60, 898, "本图采用 HTTPS 解析接口；HTTPDNS 厂商 API 与浏览器使用的标准 DoH 并非同一协议。", 26, MUTED)
    fig.save()


def timing():
    fig = Figure("traffic-https-timing-v2", 1290, "连接时序",
                 "TCP + TLS 1.3 的首次 HTTPS 请求：时间向下推进，斜线表示报文的单向传输。")
    client, server = 400, 1000
    fig.text(client, 218, "客户端", 33, weight=600, anchor="middle")
    fig.text(server, 218, "服务端", 33, weight=600, anchor="middle")
    for y, fill in [(280, "#F1F6FC"), (500, "#F0F8F6"), (720, "#FBF6EE")]:
        fig.rect(330, y, 740, 220, fill, radius=0)
    for count, y, event in [(0, 280, "发送 SYN"), (1, 500, "开始 TLS"),
                            (2, 720, "发送请求"), (3, 940, "收到首字节")]:
        fig.line(300, y, 1090, y, LINE, dashed=True)
        fig.text(60, y + 9, f"{count} RTT", 34, weight=600)
        fig.text(60, y + 50, event, 27, MUTED)
    fig.line(client, 244, client, 972, "#8EA1B8", 2)
    fig.line(server, 244, server, 972, "#8EA1B8", 2)

    def exchange(start, end, label, color):
        fig.arrow([start, end], color, width=3.5)
        left, right = sorted([start, end])
        angle = degrees(atan2(right[1] - left[1], right[0] - left[0]))
        x, y = (start[0] + end[0]) / 2, (start[1] + end[1]) / 2 - 16
        fig.text(x, y, label, 29, color, 500, "middle",
                 transform=f"rotate({angle:.3f} {x} {y})")

    exchange((client, 280), (server, 390), "SYN", BLUE)
    exchange((server, 390), (client, 500), "SYN + ACK", BLUE)
    exchange((client, 500), (server, 610), "ACK + ClientHello", TEAL)
    exchange((server, 610), (client, 720), "ServerHello … Finished", TEAL)
    exchange((client, 720), (server, 830), "Finished + HTTP 请求", "#9A6324")
    exchange((server, 830), (client, 940), "HTTP 响应首字节", "#9A6324")
    for y, title, note, color in [
        (280, "TCP 建连", "客户端等待 1 RTT", BLUE),
        (500, "TLS 1.3 握手", "再等待 1 RTT", TEAL),
        (720, "请求与响应", "再经过 1 RTT", "#9A6324"),
    ]:
        fig.line(1130, y + 5, 1130, y + 215, color, 3)
        fig.line(1130, y + 5, 1150, y + 5, color, 3)
        fig.line(1130, y + 215, 1150, y + 215, color, 3)
        fig.text(1170, y + 96, title, 32, color, 600)
        fig.text(1170, y + 141, note, 27, MUTED)
    fig.line(60, 1033, 1540, 1033)
    fig.text(60, 1080, "理想条件：全新连接，传播时延对称，无丢包或额外握手；不含 DNS 与服务端处理时间。", 26, MUTED)
    fig.text(60, 1122, "从 TCP 开始到首字节约为 3 RTT。图中不含连接复用、0-RTT 早期数据或 QUIC。", 26, MUTED)
    fig.text(60, 1164, "服务端完整握手消息：ServerHello、EncryptedExtensions、Certificate、CertificateVerify、Finished。", 25, MUTED)
    fig.text(60, 1206, "图中将相邻发送的 ACK / ClientHello、Finished / HTTP 请求合并标注，不表示同一个协议报文。", 25, MUTED)
    fig.text(60, 1248, "RTT 表示一次网络往返。实际首字节时间还会受到排队、计算、网络波动等因素影响。", 25, MUTED)
    fig.save()


def path():
    fig = Figure("traffic-request-path-v4", 1220, "请求全景",
                 "从域名解析到服务调用：区分请求实际经过的节点，以及提供地址和规则的控制面。")
    fig.box(60, 195, 280, 114, "DNS 解析器", ("返回边缘入口 IP",), "#F6F2FA", PURPLE)
    fig.arrow([(133, 390), (133, 309)], PURPLE, dashed=True)
    fig.arrow([(268, 309), (268, 390)], PURPLE, dashed=True)
    fig.text(86, 354, "查询", 24, PURPLE, anchor="middle")
    fig.text(309, 354, "地址", 24, PURPLE, anchor="middle")
    fig.arrow([(450, 250), (523, 250)], BLUE)
    fig.text(540, 259, "业务请求（响应沿调用链返回）", 26, MUTED)
    fig.arrow([(1040, 250), (1113, 250)], PURPLE, dashed=True)
    fig.text(1130, 259, "解析 / 配置关系", 26, MUTED)

    fig.box(60, 390, 280, 190, "浏览器",
            ("TCP + TLS / QUIC", "发送 HTTP 请求"), "#F0F7FB", BLUE)
    fig.box(445, 390, 300, 190, "边缘入口",
            ("CDN / WAF / TLS", "缓存命中或拦截", "可在这里提前返回"), "#F0F8F6", TEAL)
    fig.box(850, 390, 260, 190, "四层负载均衡",
            ("分配回源连接", "按部署需要设置"))
    fig.box(1215, 390, 325, 190, "七层 / API 网关",
            ("认证、配额、路由", "选择目标服务实例"), "#F0F7FB", BLUE)
    for start, end, label in [(340, 445, "HTTPS"), (745, 850, "回源"), (1110, 1215, "转发")]:
        fig.arrow([(start, 485), (end, 485)])
        fig.text((start + end) / 2, 465, label, 24, BLUE, anchor="middle")
    fig.arrow([(1377, 580), (1377, 742)])
    fig.text(1398, 666, "请求 Pod IP", 25, BLUE)
    fig.box(1215, 742, 325, 140, "应用服务 Pod",
            ("处理业务，调用依赖",), "#F0F8F6", TEAL)

    fig.rect(60, 690, 940, 195, "#FAF8FC", "#DCD3E5")
    fig.text(84, 733, "控制面：声明与下发配置，不承载业务请求", 28, PURPLE, 600)
    fig.text(84, 784, "Ingress / Gateway API：路由规则", 27)
    fig.text(84, 836, "Service / EndpointSlice：服务与端点", 27)
    fig.box(743, 755, 230, 104, "控制器", ("同步至数据面",), "#FFFFFF", PURPLE)
    fig.arrow([(610, 776), (685, 776), (685, 800), (743, 800)], PURPLE, dashed=True)
    fig.arrow([(634, 829), (685, 829), (685, 820), (743, 820)], PURPLE, dashed=True)
    fig.arrow([(973, 802), (1145, 802), (1145, 633), (1290, 633), (1290, 580)], PURPLE, dashed=True)
    fig.text(1017, 774, "配置", 25, PURPLE)

    fig.arrow([(1377, 882), (1377, 1014)])
    fig.arrow([(1377, 942), (959, 942), (959, 1014)])
    fig.arrow([(959, 942), (531, 942), (531, 1014)])
    fig.text(80, 967, "东西向 / 依赖访问", 28, weight=600)
    fig.box(390, 1014, 310, 122, "缓存 / 数据库", ("读写应用数据",))
    fig.box(815, 1014, 295, 122, "下游服务", ("SDK / 网格发起调用",))
    fig.box(1215, 1014, 325, 122, "消息服务（按需）", ("投递是否等待取决于配置",))
    fig.text(60, 1184, "图示采用网关直连端点的路径；也可经 ClusterIP 数据面转发。边缘与网关职责可合并，CDN / WAF 顺序因平台而异。", 24, MUTED)
    fig.save()


if __name__ == "__main__":
    path()
    dns()
    httpdns()
    timing()
