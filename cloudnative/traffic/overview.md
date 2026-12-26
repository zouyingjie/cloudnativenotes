# 多级分流

在浏览器中输入一个 URL，按下回车之后会发生什么？据说这是 Google 的一道面试题，看似简单，却几乎涉及了网络访问的各个环节。

以访问商品详情页为例，浏览器首先通过 DNS 解析出域名对应的 IP 地址，然后与就近的 CDN 边缘节点建立连接。如果节点上已经缓存了页面，就直接返回给浏览器，否则请求会继续回到源站，依次经过负载均衡器和应用网关，最终到达应用服务器。

![浏览器访问 CDN，回源请求经四层负载均衡和七层网关到达应用，应用先查缓存，未命中再查数据库](images/traffic-request-path-v11.png)

图中黄色箭头表示请求路径。DNS 提供入口地址，控制面向网关下发路由规则和服务实例列表，业务请求不经过这两者。为了简化，图中的响应直接从应用实例指向浏览器，实际上仍然会经过网关和 CDN 节点返回。

请求在到达应用之前，CDN、负载均衡器和网关已经逐层分担了一部分工作，本篇就沿着这条路径，依次介绍每一层的作用。

请求进入网关之后，如何选择合适的服务版本和实例，放在[流量路由](routing.md)中介绍。请求量超出处理能力时的应对办法，以及依赖的服务变慢、出错时的处理方式，则分别在[流量控制](shaping.md)和[容错设计](resilience.md)中讨论。

## 域名解析

浏览器访问 `www.example.com` 时，会先查询浏览器和操作系统的 DNS 缓存，没有找到时再向递归解析器发起查询。递归解析器一般由运营商、企业或公共 DNS 服务商提供。

假设递归解析器也没有缓存相关记录，查询过程如下。

![递归解析器依次向根服务器、.com 顶级域服务器和 example.com 权威服务器查询，取得地址后返回客户端](images/traffic-dns-resolution-v8.png)

1. 向根服务器查询，获得 `.com` 顶级域的域名服务器信息。
2. 向 `.com` 的域名服务器查询，获得 `example.com` 的权威域名服务器信息。
3. 向权威域名服务器查询 `www.example.com` 的 A 或 AAAA 记录，取得 IPv4 或 IPv6 地址。如果返回的是 CNAME 记录，还需要继续解析别名指向的域名。

同一个域名可以解析到不同的 IP 地址，因此 DNS 也常被用来调度流量，根据访问来源和各个机房的健康状况，将用户引导到就近的可用机房。不过，[解析结果会按 TTL 缓存](https://www.rfc-editor.org/rfc/rfc1034.html#section-3.6)，修改 DNS 记录后，部分客户端在一段时间内仍会使用原地址，已经建立的连接也不会随之切换。

### HTTPDNS

上述解析过程通常依赖运营商提供的递归解析器，在移动网络下并不总是可靠。有的解析器没有遵守 TTL，域名记录修改之后，用户过了很久访问的还是原来的地址。有的解析器会把查询转发给其他运营商，导致用户被调度到较远的机房，个别情况下解析结果还会被劫持。

为此，移动 App 通常会使用 [HTTPDNS](https://www.alibabacloud.com/help/en/httpdns/latest/what-is-httpdns) 来绕开运营商的解析器。App 中的 SDK 通过 HTTPS 请求指定的解析服务，取得 IP 地址和 TTL，再由 App 直接连接目标服务器。

![App 先向 HTTPDNS 服务查询 IP，再用返回的 IP 与目标服务器建立业务连接](images/traffic-httpdns-path-v5.png)

连接时虽然指定了 IP 地址，TLS 握手中的 SNI、证书主机名校验和 HTTP 请求中的 `Host` 仍使用原域名。HTTP/2 和 HTTP/3 通常用 `:authority` 表示目标主机。

## 网络传输

拿到 IP 地址之后，浏览器就可以和服务端通信了。以基于 TCP 的 HTTPS 访问为例，客户端构造好 HTTP 请求，经过 TLS 加密、TCP 分段和 IP 封装后发出，服务端收到数据后再按相反的顺序逐层还原。

![HTTPS 请求从客户端经过 TLS 加密、TCP 分段和 IP 封装，服务端逐层还原请求](images/traffic-https-data-path.png)

### TCP 与 TLS 握手

从发出报文到收到对端响应的往返时间称为 RTT（Round-Trip Time）。新建 TCP 连接并使用 [TLS 1.3](https://www.rfc-editor.org/rfc/rfc8446.html#section-2) 时，从发起连接到收到第一个 HTTP 响应的首字节，通常需要三次往返。

![新建 TCP 连接和 TLS 1.3 握手各等待约 1 RTT，发送请求到收到响应首字节还需要约 1 RTT 加上服务端处理时间](images/traffic-https-timing-v3.png)

1. **建立 TCP 连接**时，客户端发送 SYN，收到 SYN + ACK 后就可以在回复 ACK 的同时发起 TLS 握手，耗时约 1 RTT。
2. **TLS 握手**从客户端发送 ClientHello 开始。客户端收到协商结果并验证服务端证书后，就可以发送 Finished 和 HTTP 请求，耗时约 1 RTT。
3. 从发出 **HTTP 请求**到收到响应首字节，还需要约 1 RTT 加上服务端处理时间。

假设 RTT 为 50 ms，服务端处理耗时 20 ms，不考虑 DNS 解析、丢包重传和额外握手，第一次请求收到首字节需要约 `3 × 50 + 20 = 170 ms`。复用已有连接时，只需要约 `50 + 20 = 70 ms`。

首次请求的大部分时间都花在了网络往返上，相应的优化也大多围绕这一点展开。一类是减少往返的次数，比如下面介绍的 HTTP/3。另一类是让服务端离用户更近，比如后面的 CDN 和边缘网络。

### HTTP/2 和 HTTP/3

[HTTP/2](https://www.rfc-editor.org/rfc/rfc9113.html#section-5) 支持多路复用，浏览器可以在一条 TCP 连接上并发请求页面、脚本和图片。由于 TCP 按序交付数据，一旦丢包，排在缺失数据后面的其他请求也可能受阻。

为了避免这种相互影响，[HTTP/3](https://www.rfc-editor.org/rfc/rfc9114.html#section-2) 改用了基于 UDP 的 QUIC 协议。QUIC 的各个流独立交付数据，一个流丢包时，其他流可以继续接收数据。QUIC 还将传输层建连与 TLS 握手合并，理想情况下首次访问约需 2 RTT 加上服务端处理时间。

## CDN 内容分发

CDN（Content Delivery Network，内容分发网络）将静态资源缓存在各地的边缘节点，供用户就近访问。比如电商平台在大促前通常会做**缓存预热**，让 CDN 提前从源站拉取活动页的商品图片、样式表和脚本，减少活动开始时的集中回源。

### DNS 调度

接入 CDN 时，可以将源站地址配置为 `origin.example.com`，再通过 [CNAME 记录](https://help.aliyun.com/zh/cdn/add-a-cname-record-for-a-domain-name)将 `www.example.com` 指向 CDN 分配的域名 `cdn.example.net`。

以浏览器访问商品图片 `https://www.example.com/item.jpg` 为例，假设 DNS 缓存未命中。

![递归解析器根据 CNAME 记录查询 CDN 域名，取得边缘节点 IP。浏览器向边缘节点请求图片，缓存未命中时 CDN 再向源站取图](images/traffic-cdn-dns.png)

1. 递归解析器向 `example.com` 的权威域名服务器查询 `www.example.com`，拿到 CNAME 记录后，继续查询 `cdn.example.net` 的 A 或 AAAA 记录。
2. CDN 根据递归解析器的 IP 地址或查询中携带的[客户端网段](https://www.rfc-editor.org/rfc/rfc7871.html#section-1)判断用户所在地区和运营商，结合节点负载选择边缘节点。递归解析器将节点的 IP 地址返回给浏览器。
3. 浏览器与边缘节点建立 HTTPS 连接，仍使用原域名 `www.example.com` 请求 `/item.jpg`。

### 内容缓存

边缘节点上的反向代理根据域名、路径和指定的查询参数生成[缓存键](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/understanding-the-cache-key.html)。比如 `/item.jpg?w=200` 和 `/item.jpg?w=800` 返回不同宽度的图片，就要把 `w` 计入缓存键。

如果节点内有多台缓存服务器，反向代理可以通过[一致性哈希](routing.md#哈希和一致性哈希)将同一个缓存键的请求分配到同一台服务器。服务器再从内存或 SSD 中查找图片。

- **缓存命中**且图片仍在有效期内，节点直接返回图片。
- **缓存未命中**时，节点可以先查[上级缓存](https://help.aliyun.com/zh/cdn/user-guide/what-is-caching)。如果仍未命中，CDN 就解析 `origin.example.com` 并[回源](https://help.aliyun.com/zh/cdn/user-guide/back-to-origin-settings/)获取图片。节点在返回图片的同时按规则缓存一份。
- **缓存过期**后，节点可以将原图的 `ETag` 放在 `If-None-Match` 请求头中向源站验证。如果源站返回 `304 Not Modified`，节点就能继续使用原图。

DNS 记录的 TTL 决定解析结果能缓存多久。图片的缓存时间由源站的 [HTTP 缓存指令](https://www.rfc-editor.org/rfc/rfc9111.html)和 CDN 的缓存规则共同决定。包含用户收货地址的页面可以设置 `Cache-Control: private`，禁止 CDN 缓存。

## 边缘网络

边缘网络由分布在各地、靠近用户的节点组成，CDN 就是运行在边缘网络上的一种服务。经过边缘节点的并不只有可以缓存的内容，用户在商品详情页切换尺码时，查询实时库存的请求同样可以先到达边缘节点，通过安全检查后再转发给源站的库存服务。

除了 CDN，边缘网络还可以做：

- **证书卸载**：也叫 TLS 卸载，将网站的证书部署到边缘节点上，浏览器就近和节点完成 TLS 握手，由节点负责请求的解密和响应的加密。请求解密之后，节点到源站是另一条独立的连接，可以使用 HTTP，也可以[重新加密，使用 HTTPS](https://developers.cloudflare.com/ssl/concepts/)。由于回源通常要经过公网，一般会选择 HTTPS。这条连接可以由多个用户的请求复用，不用每次都重新握手。

  就近握手节省的时间相当可观。假设用户到源站的 RTT 为 150 ms，到边缘节点只有 10 ms，不考虑服务端的处理耗时，直接访问源站时，首次请求的三次往返约需 450 ms。经过边缘节点时，用户到节点的三次往返只要 30 ms，加上节点回源的 150 ms，总共约 180 ms。即使是查询库存这种无法缓存的请求，也会因此快上不少。

- **安全防护**：节点解密请求后，就可以通过 [Web 应用防火墙（WAF）](https://developers.cloudflare.com/waf/)检查其中的内容，拦截 SQL 注入、跨站脚本等攻击。比如有人在商品搜索框中输入了一段 SQL 注入语句，边缘节点识别后会直接返回 `403 Forbidden`，请求也就到不了搜索服务。

- **DDoS 防护**：DDoS 攻击通过大量的流量来占满源站的带宽，单个机房往往很难扛住。边缘网络的节点分布在各地，可以[将攻击流量分散开](https://developers.cloudflare.com/ddos-protection/frequently-asked-questions/)，在到达源站之前就把异常报文丢弃掉。如果攻击者伪装成正常用户集中请求库存接口，节点还可以根据访问频率和行为特征进行限流。

- **边缘计算**：一些简单的业务逻辑也可以放到边缘节点上运行。比如大促期间，用户访问的都是 `/sale`，[边缘函数](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/edge-functions.html)可以根据用户所在的地区返回当地的活动页。等大促结束后，再由边缘函数将用户重定向到商品列表页，整个过程都不需要修改源站的代码。

## 负载均衡

在开头的架构图中，回源域名 `origin.example.com` 解析到源站的入口 IP。四层负载均衡器将各地 CDN 节点发起的新连接分配给多台应用网关。

大促前扩容时，新网关加入负载均衡器的后端列表并通过健康检查，就可以接收新连接。整个过程中，CDN 的回源配置和 DNS 记录都不用改。

### 入口的高可用

如果所有回源请求都经过同一台负载均衡器，这台机器就成了源站的**单点**。一旦它宕机，即使网关都正常，CDN 也无法回源。

云负载均衡通常支持**多可用区容灾**。以[火山引擎 CLB](https://docs.volcengine.com/docs/load-balancer/cl-bdisasterrecoveryconfigurationfor-region-main-and-standby-availability-zones?lang=zh) 为例，一个实例可以部署在同一地域的两个可用区，对外提供一个入口 IP。

假设 A 区为主，B 区为备。正常时，A 区的负载均衡器将新连接分配给两区的网关。A 区整体故障后，B 区的负载均衡器自动接管流量，将新连接转发给本区的网关。CDN 仍然访问原来的 IP，无需修改 DNS 记录。

后端网关也要跨区部署，并[预留足够的容量](https://aws.amazon.com/builders-library/static-stability-using-availability-zones/)。比如高峰期每秒有 2 万次回源请求，平时两区各处理一半，切换后 B 区就要独立处理每秒 2 万次请求。

![入口故障前后的流量路径。A 故障后，云负载均衡切到 B 区，VRRP 由节点 B 接管虚拟 IP，DNS 只返回地域 B 的地址，Anycast 将发往同一 IP 的流量转到机房 B](images/traffic-entry-ha.png)

图中黄色箭头表示新连接的去向。切换时，已建立的连接可能需要重建。

- 自建负载均衡时，同一二层网络内的两台机器可以通过 **[VRRP](https://www.rfc-editor.org/rfc/rfc9568.html#section-3)** 共用一个虚拟 IP（VIP）。主节点故障后，备节点接管 VIP。
- 跨地域容灾可以采用 **DNS 调度**。例如两个地域各部署一套主备 CLB，各有一个入口 IP。[云调度 GTM](https://docs.volcengine.com/docs/traffic-route-dns-suite/traffic-routing-and-disaster-recovery-with-volcano-engine-clb?lang=zh) 检测到地域 A 的入口故障后，只返回地域 B 的 IP。DNS 缓存过期前，部分 CDN 节点仍可能访问故障地址。
- CDN 的公网入口可以采用 **[Anycast（任播）](https://www.rfc-editor.org/rfc/rfc4786.html#section-4.4.1)**，由多个机房通过 BGP 通告同一个 IP 前缀。机房 A 的路由撤回并完成收敛后，发往同一 IP 的新连接会转到其他机房。

## 应用网关

负载均衡器只负责分配连接，并不关心请求的内容。校验用户身份、按路径转发请求这类工作，如果由每个业务服务各自实现，就会有大量重复的代码，因此通常会放到应用网关中统一处理。

应用网关是各个业务服务的统一入口。比如用户打开商品详情页时，浏览器可以分别请求商品介绍和实时库存，也可以只发一次请求，由网关调用商品服务和库存服务，[合并结果](https://learn.microsoft.com/zh-cn/azure/architecture/microservices/design/gateway)后返回。

| 处理环节 | 常见做法 |
| --- | --- |
| 认证与鉴权 | 校验[访问令牌](../../common-design/security/auth.md#bearer-认证)，检查调用方是否有权访问该接口 |
| 流量控制 | 按接口、租户或调用方[限流](shaping.md#入口限流)，限制同时处理的请求数 |
| 请求转发 | 确定目标服务，按需改写路径、增删请求头，设置调用后端的[超时时间](resilience.md#超时预算) |
| 响应处理 | 设置跨域响应头，压缩响应内容，统一错误响应格式 |
| 可观测性 | 记录[访问日志](../observability/logging.md#访问日志)，统计请求量、错误率和响应时间，传递[链路追踪上下文](../observability/trace.md#上下文传递) |

网关的路由规则和后端实例会经常变化，开头架构图中的控制面就负责更新这些配置。以 Kubernetes 为例，控制器将 [Ingress 或 Gateway API](../kubernetes/network.md#ingress-与-gateway) 声明的规则转换成网关配置。网关可以通过 Service 的虚拟 IP 访问后端，也可以根据 [EndpointSlice](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/) 中的地址直接访问 Pod。

请求经过网关到达商品服务后，商品服务先从[分布式缓存](../../distributed-system-engineering/cache.md#缓存的读写)读取商品详情，未命中时再查询数据库并回填缓存。查询结果沿着原路，经网关和 CDN 边缘节点返回给浏览器，一次完整的访问就结束了。

[下一篇：流量路由](routing.md)
