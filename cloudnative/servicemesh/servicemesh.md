# 服务网格产品与生态

上一篇介绍了服务通信从 TCP/IP 协议栈、公共类库到服务网格的演进过程。目前服务网格的产品有很多，控制平面加数据平面的整体架构基本一致，区别主要在于代理部署在哪里、使用什么代理，以及如何与已有的服务体系配合。本篇选取几个有代表性的产品做简要介绍。

## Istio

[Istio](https://istio.io/) 由 Google、IBM 和 Lyft 在 2017 年联合推出，2023 年 7 月从 [CNCF 毕业](https://www.cncf.io/projects/istio/)，是目前功能最完整、生态最丰富的服务网格产品。

Istio 的控制平面是 Istiod，主要负责三件事：

- **服务发现**：从 Kubernetes 等平台获取服务和实例信息，转换为代理可以识别的格式。
- **配置下发**：将用户编写的路由、熔断等规则转换为 Envoy 配置，在运行时下发给各个代理。
- **证书管理**：作为 CA 为工作负载签发证书，用于服务之间的 mTLS 加密通信。

数据平面则有 Sidecar 和 Ambient 两种模式。

### Sidecar 模式

Sidecar 模式是 Istio 最早支持的模式，每个 Pod 中都会注入一个 Envoy 代理，四层和七层的流量都由它处理。这种模式隔离性好，每个工作负载有自己的代理和证书，缺点是资源开销会随着 Pod 数量增长。

根据 Istio 1.24 的[性能测试](https://istio.io/latest/docs/ops/deployment/performance-and-scalability/)，在每秒 1000 个请求、每个请求 1 KB 负载的情况下，单个 Sidecar 大约消耗 0.20 vCPU 和 60 MB 内存。假设集群中有 500 个 Pod，仅 Sidecar 的内存就需要 `500 * 60 MB = 30 GB`。代理的内存占用还与其持有的配置量有关，服务和路由规则越多，占用的内存也越多。

除了资源开销，Sidecar 与应用部署在同一个 Pod 中，生命周期也绑定在了一起，升级代理版本时需要重建 Pod，业务服务也要跟着重启一遍。

### Ambient 模式

为了解决上述问题，Istio 在 2022 年推出了 Ambient 模式，并在 2024 年 11 月发布的 [1.24 版本](https://istio.io/latest/blog/2024/ambient-reaches-ga/)中正式可用。Ambient 模式将代理从 Pod 中移了出来，并把四层和七层的处理拆分成两个组件：

- **ztunnel**：以 DaemonSet 的方式运行在每个节点上，负责四层流量的转发、mTLS 加密和四层授权，由节点上的 Pod 共用。
- **waypoint**：基于 Envoy 的七层代理，负责按请求头路由、重试、七层授权等功能，通常按命名空间部署，不需要七层功能时可以不部署。

同样是上面的测试条件，单个 ztunnel 大约消耗 0.06 vCPU 和 12 MB 内存，单个 waypoint 大约消耗 0.25 vCPU 和 60 MB 内存。如果只需要服务间的加密通信，部署 ztunnel 就够了，需要七层治理的服务再单独启用 waypoint。应用加入网格也只需要给命名空间打标签，不用重启 Pod。

代价是隔离性有所降低。ztunnel 由节点上的 Pod 共用，它出现故障时会影响整个节点上的网格流量，同时它也持有该节点上所有工作负载的证书。

## Linkerd

[Linkerd](https://linkerd.io/) 是最早的服务网格产品。1.x 版本使用 Scala 编写，运行在 JVM 上，部署在每个 Pod 中显得过重，2.x 版本因此进行了重写，控制平面使用 Go，数据平面则使用 Rust 编写了专用的代理 [linkerd2-proxy](https://github.com/linkerd/linkerd2-proxy)。

与 Istio 使用的 Envoy 不同，linkerd2-proxy 只服务于服务网格这一个场景，没有做成通用代理，因此体积小、需要配置的内容也少。Linkerd 的整体思路也是如此，mTLS、指标收集和基于延迟的负载均衡都是开箱即用的，但可扩展性不如 Istio。

需要注意的是，Linkerd 开源项目目前只发布 [edge 版本](https://linkerd.io/releases/)，稳定版本由 Buoyant 等厂商提供，选型时要将这一点考虑进去。

## Cilium

[Cilium](https://docs.cilium.io/en/stable/network/servicemesh/) 本身是 Kubernetes 的网络插件，在此基础上扩展出了服务网格的能力。它使用 eBPF 在内核中处理 IP、TCP、UDP 等三四层流量，HTTP、gRPC 等七层协议则交给节点上共用的 Envoy 处理，同样不需要在 Pod 中注入 Sidecar。

如果集群已经使用 Cilium 作为网络插件，可以直接启用这部分功能，少维护一套组件。反过来，如果只是为了服务网格而更换整个集群的网络插件，改造成本和风险就比较高了。

## EaseMesh

[EaseMesh](https://github.com/megaease/easemesh) 是我们在 MegaEase 开源的服务网格产品，主要面向 Spring Cloud 应用。

上一篇提到 Spring Cloud 是微服务架构的主流形态，这类应用迁移到服务网格时会遇到两个问题：

- **服务发现的冲突**：Spring Cloud 应用通过 Eureka、Consul、Nacos 等注册中心获取实例地址，然后由客户端选择实例发起调用。而 Istio 等产品依赖的是 Kubernetes 的 Service 和 DNS，两套服务发现机制并存，会让负载均衡和路由规则难以生效。
- **应用内部不可见**：代理只能看到进出服务的流量。一个接口响应变慢，从代理上只能看到总耗时，不知道时间是花在了 SQL 查询、Redis 访问还是业务代码上。

针对第一个问题，EaseMesh 的边车直接兼容了 Eureka、Consul、Nacos 的接口，应用只需要将注册中心的地址改为本地边车，业务代码不用修改。针对第二个问题，EaseMesh 在注入边车的同时还会注入 [EaseAgent](https://github.com/megaease/easeagent)，这是一个基于字节码增强的 Java Agent，用来收集应用内部的指标和调用链。

边车和控制平面都基于我们开源的流量网关 [Easegress](https://github.com/easegress-io/easegress) 实现，入口网关也使用它，南北向和东西向的流量可以使用同一套技术栈来管理。具体的实现会在[服务网格的设计](design.md)中展开。

EaseMesh 的适用范围也比较明确，它原生支持的是 Java Spring Cloud 应用，治理的是 HTTP 流量，访问 MySQL、Redis、Kafka 等中间件的流量不经过边车。其他语言的服务需要遵守一定的[接入协议](https://github.com/megaease/easemesh/blob/main/docs/sidecar-protocol.md)，并且得不到 Java Agent 提供的观测数据。

## 产品对比

| 产品 | 数据平面 | 代理位置 | 适用场景 |
| --- | --- | --- | --- |
| Istio Sidecar | Envoy | 每个 Pod | 需要完整的流量治理能力，对隔离性要求高 |
| Istio Ambient | ztunnel、Envoy | 节点、命名空间 | Pod 数量多，以加密通信为主，部分服务需要七层治理 |
| Linkerd | linkerd2-proxy | 每个 Pod | 功能需求简单，希望降低运维成本 |
| Cilium | eBPF、Envoy | 节点 | 已使用 Cilium 作为网络插件 |
| EaseMesh | Easegress、EaseAgent | 每个 Pod | 已有 Spring Cloud 应用，希望少改动接入 |

除此之外，[Consul](https://developer.hashicorp.com/consul/docs/connect) 和 [Kuma](https://kuma.io/) 也提供了服务网格功能，数据平面同样使用 Envoy，对虚拟机环境的支持比较好，适合服务没有全部迁移到 Kubernetes 的情况。

## 标准与接口

每个服务网格产品都有自己的一套配置，比如 Istio 使用 VirtualService 和 DestinationRule 描述路由规则，更换产品就意味着这些配置都要重写。为此社区先后做过几次标准化的尝试。

**SMI**

[SMI](https://smi-spec.io/)（Service Mesh Interface）由微软等公司在 2019 年发起，定义了流量拆分、访问控制和指标等通用接口。EaseMesh 的跨租户访问控制就是按照 SMI 规范实现的。不过 SMI 只能覆盖各个产品功能的交集，没有得到广泛的采用，已于 2023 年 9 月被 [CNCF 归档](https://www.cncf.io/projects/service-mesh-interface-smi/)。微软基于 SMI 实现的 Open Service Mesh 也在同年[归档](https://www.cncf.io/projects/open-service-mesh/)。

**Gateway API**

Gateway API 最初用来替代 Ingress 管理集群的入口流量，后来通过 [GAMMA](https://gateway-api.sigs.k8s.io/docs/mesh/) 工作组扩展到了服务网格，相关内容从 v1.1.0 起进入标准通道。在服务网格中使用时，将 HTTPRoute 的 `parentRefs` 指向 Service 即可：

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: restaurant
spec:
  parentRefs:
    - group: ""
      kind: Service
      name: restaurant
      port: 80
  rules:
    - backendRefs:
        - name: restaurant-v1
          port: 80
          weight: 90
        - name: restaurant-v2
          port: 80
          weight: 10
```

上述配置将访问 restaurant 服务的请求按 9:1 的比例分给 v1 和 v2 两个版本。Istio、Linkerd、Cilium 都已支持这种方式，新建的服务网格建议优先使用 Gateway API，它没有覆盖到的功能再使用产品自己的配置。

**xDS**

前两者面向的是使用者，[xDS](https://www.envoyproxy.io/docs/envoy/latest/api-docs/xds_protocol) 则是控制平面与代理之间的通信协议。它最早是 Envoy 用来动态获取监听器、路由、集群和实例等配置的一组接口，后来 gRPC 也支持了 xDS，应用可以不经过代理，由 gRPC 类库直接从控制平面获取配置，这种方式也被称为 Proxyless。

可以看到 Proxyless 又将控制逻辑放回了类库中，只是配置由控制平面统一管理。它省去了代理转发的开销，但也重新受到了语言和类库版本的限制。

## 选型建议

服务网格解决的是服务数量多、语言不统一时的治理问题，同时也会引入新的复杂度。请求链路上多了代理，排查问题时就需要多考虑一层，团队还要有人能够维护控制平面。选型时可以参考以下几点：

1. 如果只有十几个服务，且使用同一种语言，继续使用 Spring Cloud 这类框架加上网关就能满足需求，没有必要引入服务网格。
2. 先确定最需要解决的问题。只需要加密通信和基础指标，可以选择 Linkerd 或 Istio 的 Ambient 模式。需要复杂的路由和扩展能力，再考虑部署完整的 Istio。
3. 考虑存量服务的改造成本，包括现有的注册中心如何迁移、是否有非 HTTP 协议、是否还有运行在虚拟机上的服务。
4. 使用自己的业务进行压测，对比接入前后的延迟和资源占用。官方的测试数据与硬件、请求大小、启用的功能都有关，只能作为参考。
5. 从非核心服务开始逐步接入，并保留快速退出网格的手段，稳定运行一段时间后再扩大范围。
