# 流量路由

互联网企业的业务系统大多采用分布式集群部署。无论是单体应用还是微服务，通常都会部署多个实例来保证高可用，并通过水平扩容提高系统的处理能力。

为了统一对外提供服务，规模较大的系统通常采用[多级负载均衡](overview.md#负载均衡)，先将客户端的连接分配给多台网关，再由网关将请求转发给相应的服务实例。

网关转发请求时，既要确定请求交给哪个服务的哪个版本，也要从这个版本的多个实例中选出一个来处理。本篇先介绍如何通过负载均衡选择实例，再介绍如何通过路由规则选择版本，以及新版本上线时如何进行灰度和流量复制。

## 负载均衡

**负载均衡**（Load Balancing，简称 LB）指的是按照一定的策略将连接或请求分配给多个服务实例。负载均衡器通常还会定期检查实例的健康状况，停止向异常实例分配新的流量。

### 负载均衡架构

服务间调用常用的负载均衡架构有以下三种。图中青绿色的组件负责选择服务实例，黄色箭头表示请求路径。

![三种负载均衡架构中，分别由独立代理、客户端 SDK 和本地代理选中服务实例 B](images/traffic-lb-architectures-v5.png)

#### 集中式代理

采用集中式代理时，调用方只需要知道代理集群的地址，服务实例列表的维护、实例的选择和请求的转发都由代理完成。由于所有调用方共用一组代理，代理集群自身的容量和高可用也就变得十分重要。

#### 客户端负载均衡

采用客户端负载均衡时，选择实例的工作由调用方自己完成。调用方的 SDK 通过[服务发现](../service/discovery.md)获取服务实例列表，选定实例后直接发起请求，省去了一层代理转发。

在 Kubernetes 中使用 gRPC 时，经常会遇到扩容后新增的 Pod 几乎没有流量的情况。这是因为 gRPC 基于 HTTP/2，所有调用都复用同一条连接，而 Service 只在建立连接时选择一次 Pod，后续的调用就一直由这个 Pod 处理。

因此 gRPC 服务通常会改用 [Headless Service](../kubernetes/network.md#dns-for-service)，让客户端通过域名解析出各个 Pod 的 IP 地址，由客户端自己来选择。gRPC [默认的策略](https://grpc.io/docs/guides/custom-load-balancing/)是 `pick_first`，只使用第一个能连接上的地址，所以还要将策略改为 `round_robin`，客户端才会与各个 Pod 都建立连接，轮流发起调用。

不过，只要已有的连接都正常，客户端通常不会主动重新解析域名，也就发现不了扩容出来的 Pod。因此还可以在服务端设置[连接的最长存活时间](https://grpc.io/docs/guides/keepalive/)（`MAX_CONNECTION_AGE`），定期关闭旧连接，促使客户端重新解析域名，与新的 Pod 建立连接。

#### 本地代理

每个调用方实例都配有一个本地代理，由代理选择服务实例并转发请求。这样可以避免在不同语言的 SDK 中重复实现负载均衡。

比如 [Istio](https://istio.io/latest/docs/ops/deployment/architecture/) 采用 [Sidecar 模式](../servicemesh/communication.md#服务网格时代)时，Envoy 和调用方部署在同一个 Pod 中，服务实例列表和路由规则由 Istiod 下发。

### 四层和七层负载均衡

四层和七层分别对应 OSI 网络模型中的传输层和应用层。以 HTTP/2 为例，四层负载均衡按 **TCP 连接**分配流量，七层负载均衡可以按 **HTTP 请求**分配流量。

#### 四层负载均衡

客户端向虚拟 IP 地址（VIP）的 443 端口发起 TCP 连接时，负载均衡器根据目的 IP、端口和协议找到对应的后端服务，选择一个实例处理这条连接。

负载均衡器通常用**五元组**（源 IP、源端口、目的 IP、目的端口、传输层协议）标识连接，在连接表中记录对应的实例。后续报文查表后转发给同一个实例，无需解析应用层数据。

| 转发方式 | 转发过程 |
| --- | --- |
| [网络地址转换（NAT）](https://www.linuxvirtualserver.org/VS-NAT.html) | 负载均衡器将请求报文的目的 IP 改为后端 IP，响应报文经过负载均衡器时再将源 IP 改回 VIP。 |
| [直接路由（DR）](https://www.linuxvirtualserver.org/VS-DRouting.html) | 负载均衡器将目的 MAC 地址改为后端服务器的 MAC 地址，目的 IP 仍为 VIP。后端服务器直接向客户端返回响应。 |
| [TCP 代理](https://docs.cloud.google.com/load-balancing/docs/load-balancing-overview) | 代理分别和客户端、后端服务器建立 TCP 连接，在两条连接之间转发字节流。 |

DR 模式下，负载均衡器和后端服务器通常需要在同一个二层网络中，后端服务器也要配置 VIP。由于负载均衡器和后端服务器配置了相同的 IP，还需要[禁止后端服务器响应 VIP 的 ARP 请求](https://www.linuxvirtualserver.org/docs/arp.html)，否则客户端的报文可能会绕过负载均衡器，直接到达某台后端服务器。文件下载等场景的响应流量远大于请求流量，采用 DR 可以节省负载均衡器的带宽。

[UDP](https://docs.aws.amazon.com/elasticloadbalancing/latest/network/introduction.html) 没有建立连接的过程，通常将一段时间内五元组相同的数据报视为同一条流，转发给同一个实例。

#### 七层负载均衡

七层负载均衡器需要解析应用层协议。比如 HTTP 网关可以根据域名、路径、请求头等信息匹配路由，再从目标服务中选择一个实例。对于 HTTPS，网关需要先解密才能读取请求路径和请求头。

HTTP/1.1 的[持久连接](https://www.rfc-editor.org/rfc/rfc9112.html#section-9.3)允许多次请求复用一条 TCP 连接，[HTTP/2](https://www.rfc-editor.org/rfc/rfc9113.html#section-5) 还支持在同一条连接上并发发送请求。客户端到网关、网关到后端是两段独立的连接。网关可以为每个请求单独选择实例，再从[连接池](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/connection_pooling)中取出与该实例建立好的连接转发请求。

对于 gRPC，每次 RPC 调用都可以单独选择实例，但同一次[流式调用](https://grpc.io/docs/guides/performance/)中的多条消息仍由同一个实例处理。

#### 四层和七层配合使用

四层负载均衡转发开销较小，适合在入口分配连接，由多台七层网关分担 TLS 握手、数据加解密和 HTTP 解析等工作。

下图中，四层负载均衡将一条 TCP 连接分配给网关 G₂。G₂ 将这条连接上的三次 HTTP 请求按轮询顺序分别转发给 A、B、C。

![同一条 TCP 连接上的三个请求都经过网关 G₂，网关按请求分别转发给 A、B、C](images/traffic-lb-levels.png)

增加网关节点后，这条连接仍由 G₂ 处理。增加应用实例后，G₂ 更新实例列表，就可以把这条连接上的新请求转发给新实例。

#### 摘流排空

实例下线前，先停止给它分配新流量，叫做**摘流**。等已经接收的请求处理完再退出，叫做**排空**。

七层网关摘除实例 B 后，后续请求可以直接转发给 A 和 C。四层负载均衡只能停止给 B 分配新连接，已有的长连接上仍可能收到新请求。使用 HTTP/2 时，B 可以发送 [`GOAWAY` 帧](https://www.rfc-editor.org/rfc/rfc9113.html#section-6.8)，通知客户端停止在这条连接上创建新的流。

在 Kubernetes 中滚动发布时，如果偶尔出现几个连接失败的请求，通常也和摘流的时机有关。[删除 Pod](../kubernetes/pod.md) 时，摘除端点和终止容器是同时进行的。容器可能已经退出了，各个节点和网关上的转发规则却还没有更新，仍然会将新请求发给这个 Pod。

常见的做法是在 `preStop` 中等待几秒，让摘流先生效，再通知应用退出。

```yaml
spec:
  terminationGracePeriodSeconds: 60
  containers:
    - name: inventory
      lifecycle:
        preStop:
          exec:
            command: ["sleep", "10"]
```

应用收到 `SIGTERM` 后，再等待正在处理的请求完成。`terminationGracePeriodSeconds` 包含了 `preStop` 的执行时间，按照上面的配置，留给应用排空的时间就是 50 秒，超过之后进程会被强制终止。

### 负载均衡算法

#### 轮询和加权轮询

**轮询**（Round Robin）按 `A B C A B C` 的顺序依次分配请求，适用于实例处理能力相近、请求开销差别不大的场景。

如果压测时 A、B、C 每秒分别能处理 4000、2000、1000 次请求，可以采用**加权轮询**（Weighted Round Robin），将权重设为 4、2、1。

按 `A A A A B B C` 分配时，前四次请求都集中在 A 上。[平滑加权轮询](https://dubbo.apache.org/zh-cn/overview/what/core-features/load-balance/)将这四次请求分散到整个轮询周期中，分配顺序为 `A B A C A B A`。

每个实例的当前权重初始为 0。每次分配请求时，先给各实例累加各自的配置权重，选出当前权重最大的实例，再从它的当前权重中减去所有实例的配置权重之和。

比如第一次累加后为 `(4, 2, 1)`，选中 A，扣减 7 后为 `(-3, 2, 1)`。第二次累加后为 `(1, 4, 2)`，选中 B。

#### 随机和加权随机

**随机**（Random）算法每次随机选择一个可用实例，无需维护轮询顺序。采用**加权随机**（Weighted Random）时，权重为 4、2、1 的三个实例每次被选中的概率分别为 4/7、2/7、1/7。长期来看，分配比例接近 4∶2∶1，单看 7 次请求，C 可能一次也没被选中。

#### 最少连接和最少请求

连接的持续时间有长有短，轮询分配的连接数相同，实际保留的连接数可能相差很大。**[最少连接](https://www.linuxvirtualserver.org/docs/scheduling.html)**（Least Connections）优先将新连接分配给当前活动连接数最少的实例。

HTTP/2 支持多路复用，连接数少的实例可能正在处理更多的请求。**最少请求**（Least Request）统计的是各个实例尚未完成的请求数。网关每转发一个请求就加 1，请求结束时减 1。

| 实例 | 活动连接数 | 正在处理的请求数 |
| --- | --- | --- |
| A | 1 | 20 |
| B | 2 | 2 |
| C | 3 | 5 |

上例中，A 的连接数最少，会分到下一条连接。B 尚未完成的请求最少，采用最少请求算法时会分到下一次请求。

实例较多时，可以随机选出两个实例，只比较这两个实例的请求数，省去遍历整个实例列表的开销。这就是 **Power of Two Choices（P2C）**。比如抽到 A 和 C，就选 C。[Envoy](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/load_balancing/load_balancers#weighted-least-request) 的最少请求算法在实例等权时默认采用这种方式。

#### 哈希和一致性哈希

库存服务使用本地缓存时，可以按商品 ID 的哈希值选择实例，让同一商品的查询尽量落在同一个实例上，提高缓存命中率。

直接用 `hash(商品 ID) % 实例数` 作为实例下标，扩缩容时大量请求会换到其他实例。比如将实例数从 3 增加到 4，哈希值 0～11 中，只有 0、1、2 的取模结果保持不变。

[一致性哈希](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/load_balancing/load_balancers#ring-hash)（Consistent Hashing）的一种常见实现是将实例地址和商品 ID 都映射到哈希环上。从商品所在的位置顺时针查找，遇到的第一个实例负责处理该商品的查询。

![一致性哈希扩容前后，哈希值为 10 的商品从 B 改由 D 处理，哈希值为 30 的商品仍由 B 处理](images/traffic-lb-hash-ring.png)

图中新增实例 D 后，只有哈希值落在 `(0, 20]` 的商品由 B 转到 D，其他商品的查询仍然发给原来的实例。

实际使用时，通常将每个实例映射成多个**虚拟节点**，分散在环上，使各实例负责的区间大小更均匀。在[数据分区](../../distributed-system-theory/sharding.md#一致性哈希)中，一致性哈希也用来决定数据保存在哪个节点上。不过，同一个热门商品的查询仍会集中到一个实例上。

## 细粒度路由控制

负载均衡假定各个实例提供的服务是一样的，选择哪一个都可以。如果不同的请求要交给不同的服务，或者同一个服务同时运行着新旧两个版本，网关就需要先根据**路由规则**确定目标服务和版本，再通过**负载均衡算法**从中选择一个实例。

### 按域名和路径路由

比如订单服务和库存服务共用 `api.example.com` 这个域名，可以在 [Nginx](https://nginx.org/en/docs/http/load_balancing.html) 中按路径转发请求。

```nginx
upstream orders {
    server 10.0.1.1:8080;
    server 10.0.1.2:8080;
}

upstream inventory {
    server 10.0.0.1:8080;  # 实例 A
    server 10.0.0.2:8080;  # 实例 B
    server 10.0.0.3:8080;  # 实例 C
}

server {
    listen 80;
    server_name api.example.com;

    location /orders/ {
        proxy_pass http://orders;
    }

    location /inventory/ {
        proxy_pass http://inventory;
    }
}
```

`server_name` 匹配域名，`location` 匹配路径，`proxy_pass` 指定后端服务。比如 `POST /orders/` 转发给订单服务。收到 `GET /inventory/1001` 时，Nginx 从库存服务的 A、B、C 中按轮询顺序选出一个实例处理请求。

### 按请求头和权重路由

假设库存服务的 A、B 运行 v1，C 运行 v2。直接按实例轮询，v2 会分到约 1/3 的流量。而灰度发布时，往往是让测试人员全部访问 v2，普通用户只有 10% 的请求访问 v2。

网关先清除外部传入的 `x-test-user` 请求头，认证后再给测试人员的请求加上 `x-test-user: true`。

以 Istio 为例，通过 [DestinationRule](https://istio.io/latest/docs/reference/config/networking/destination-rule/) 按版本标签将实例分为 v1、v2 两组，在 [VirtualService](https://istio.io/latest/docs/reference/config/networking/virtual-service/) 的 `spec.http` 中配置路由规则。

```yaml
http:
  - match:
      - headers:
          x-test-user:
            exact: "true"
    route:
      - destination:
          host: inventory
          subset: v2
  - route:
      - destination:
          host: inventory
          subset: v1
        weight: 90
      - destination:
          host: inventory
          subset: v2
        weight: 10
```

Istio 从上到下匹配，第一条规则将测试人员的请求转发给 v2，第二条规则对剩余请求按权重分流。

这里配置的是**版本权重**。给 v2 增加一个实例 D 后，普通用户的请求仍有 10% 发给 v2。假设各版本内部采用等权轮询，1000 次普通用户请求的分配情况大致如下。

| 版本 | 路由权重 | 扩容前 | 扩容后 |
| --- | --- | --- | --- |
| v1 | 90% | A、B 各 450 次 | A、B 各 450 次 |
| v2 | 10% | C 处理 100 次 | C、D 各 50 次 |

将第二条规则中 v2 的权重调为 0 后，测试人员仍会命中第一条规则。要完全停止向 v2 分流，还需停用第一条规则。

### 就近访问

为了保证高可用，服务的实例通常会分布在多个可用区。如果订单服务每次调用库存服务都随机选择实例，就会有一部分请求跨可用区，不仅延迟更高，有的云厂商还会对跨可用区的流量收费。因此通常会优先调用同一可用区的实例，本区没有可用实例时，再转发到其他可用区。

在 Kubernetes 中，可以将 Service 的 [`trafficDistribution`](https://kubernetes.io/docs/reference/networking/virtual-ips/#traffic-distribution) 设置为 `PreferSameZone`，较早的版本中对应的值为 `PreferClose`。

```yaml
apiVersion: v1
kind: Service
metadata:
  name: inventory
spec:
  selector:
    app: inventory
  trafficDistribution: PreferSameZone
  ports:
    - port: 80
      targetPort: 8080
```

不过，各个可用区的实例数不均衡时，就近访问也可能让部分实例过载。假设订单服务的请求平均来自 A、B 两个可用区，库存服务在 A 区有 3 个实例，B 区只有 1 个。原来 4 个实例各处理 25% 的请求，就近访问后，B 区唯一的实例就要独自处理 50% 的请求。Kubernetes 只在本区没有可用实例时才会转发到其他可用区，并不会考虑实例是否过载，因此部署时要让实例在各个可用区均匀分布。

### 会话保持

应用将 Session 保存在本地内存中时，需要尽量将同一会话的请求转发给同一个实例，也叫粘性会话（Sticky Session）。

比如第一次请求由 B 处理，负载均衡器在响应中写入标识 B 的 Cookie。浏览器后续请求带上这个 Cookie，负载均衡器就能继续将请求转发给 B。B 宕机后，保存在本地的 Session 也会丢失，因此更常见的做法是将 Session 保存到共享存储中，具体可以参考[分布式会话](../../distributed-system-engineering/session.md#会话共享)。

## <span id="流量着色">流量着色与泳道</span>

[按权重路由](#按请求头和权重路由)可以让约 10% 的请求访问新版本，但每次请求都是独立选择的，同一个用户刚刚看到了新功能，刷新一下页面可能又回到了旧版本。因此灰度发布时常常按用户 ID 分组，让一批固定的用户持续访问新版本。

比如计算 `hash(发布标识, 用户 ID) % 10000`，结果小于 1000 的用户访问新版本，其余用户访问原版本。将阈值提高到 2000，原来的灰度用户仍在灰度组中。加入发布标识后，每次发布选中的用户也不一样，避免总是同一批用户最先试用新版本。

哈希值分布均匀时，初始灰度组约占用户总数的 10%。由于每个用户的访问频率不同，这些用户的请求量未必占总请求量的 10%。

网关在认证后将分组结果写入请求头，比如 `x-lane: canary`，这种给请求加上路由标记的做法叫做**流量着色**。和前面的 `x-test-user` 一样，网关应先清除外部传入的同名请求头，防止客户端自行指定分组。

### 泳道传播

实际发布时，一个功能往往涉及多个服务。假设一次请求依次调用 A、B、C 三个服务，其中 A 和 B 需要一起升级，C 保持不变。灰度用户访问 A 的 v2 版本后，后续调用也要进入 B 的 v2 版本，否则新版的 A 调用了旧版的 B，功能就不完整了。这样由同一标记选出的一组服务版本，通常称为**泳道**。

![普通请求经过 A 和 B 的 v1，灰度请求经过 A 和 B 的 v2，两条泳道共用兼容的 C v1](images/traffic-release-lanes-v5.png)

服务 B 的路由规则和前面的例子类似，匹配到 `x-lane: canary` 就转发给 v2。关键在于 A 调用 B 时，请求中要带有这个标记。

即使使用了服务网格，这一步通常也需要应用配合。A 的代理可以看到 A 收到的请求和发出的请求，但 A 会同时处理很多请求，代理无法判断某个发出的请求是由哪个收到的请求触发的，只有应用自己才知道。因此 A 需要把入口的标记复制到新的 HTTP 请求头或 RPC 上下文中，这和传递[链路追踪上下文](../observability/trace.md#上下文传递)是同样的道理，很多时候也可以借助链路追踪的 SDK 来完成。经过消息队列时，还要将标记写入消息属性，由消费端识别。

如果 C 的接口与两个版本都兼容，就可以共用同一组实例。如果 A v2 只能调用 B v2，B v2 不可用时就不能随意回退到 B v1。服务网格中的具体实现可以参考[全链路灰度](../servicemesh/design.md#全链路灰度)，灰度、蓝绿和影子部署的做法见 [CI/CD 最佳实践](../devops/cicd.md#部署策略)。

## 流量复制与回放

灰度发布时，即使只有少量用户访问新版本，出现问题也会影响到他们。**流量复制**则可以在用户使用之前，先用真实的请求来验证新版本，也叫流量镜像。网关将请求转发给线上服务的同时，复制一份发给影子服务，只将线上服务的响应返回给用户。

以 1000 次请求为例，分别将新版本的路由权重和镜像采样率设为 10%，两个版本收到的请求量大致如下。

| 方式 | 原版本 | 新版本 | 由谁响应用户 |
| --- | ---: | ---: | --- |
| 按权重分流 | 900 次 | 100 次 | 处理该请求的版本 |
| 流量镜像 | 1000 次 | 100 次 | 原版本 |

比如 [APISIX](https://apisix.apache.org/docs/apisix/plugins/proxy-mirror/) 的 `proxy-mirror` 插件可以通过 `sample_ratio` 设置采样比例。插件会忽略影子服务的响应，因此只能通过影子服务的错误率、响应时间等指标来判断是否正常。要比较两个版本的处理结果，需要用请求 ID 关联两边的输出，再过滤时间戳等动态字段。

流量复制使用的是当前的请求。如果线上问题已经发生，或者想在压测时模拟昨天高峰期的流量，就需要**流量回放**，将之前记录下来的请求重新发送给服务。回放时保留原始请求间隔，可以模拟线上流量的变化。缩短间隔，则可以增加单位时间内的请求量。

无论是复制还是回放，请求都会实际执行。比如复制一条发送短信的请求，即使丢弃响应，短信也可能发出两次。因此写操作需要使用独立的数据库、缓存和消息队列，外部调用可以接入沙箱或模拟服务。数据隔离的做法见[全链路压测](../../common-design/testing/load.md#压测数据的隔离)。

[下一篇：流量控制](shaping.md)
