# 服务网格的设计

前两篇介绍了服务网格的由来和常见的产品，本篇以我们开源的 [EaseMesh](https://github.com/megaease/easemesh) 为例，介绍服务网格是如何设计和实现的，并在关键的地方与 Istio 做对比。

## 整体架构

EaseMesh 的整体架构如下图所示，同样分为控制平面和数据平面。

![EaseMesh 架构，控制平面由 Easegress 集群组成，数据平面由业务服务、JavaAgent 和边车组成，Mesh Ingress 处理入口流量，Operator 负责注入](images/easemesh-architecture.png)

- **控制平面**：由一组 Easegress 节点组成，默认 3 个副本，内置 etcd，用来保存服务、实例和治理规则。
- **边车**：同样是 Easegress，与业务容器运行在同一个 Pod 中，负责服务注册发现和流量转发。
- **EaseAgent**：以 Java Agent 的方式运行在业务进程中，负责收集指标和调用链，并在服务间传递请求头。
- **Mesh Ingress**：集群的入口网关，将外部请求转发给网格中的服务。
- **Operator**：监听 Kubernetes 中工作负载的创建和更新，自动注入边车和 EaseAgent。

控制平面、边车和 Mesh Ingress 使用的是同一个程序，启动时根据配置中的标签决定以哪种角色运行。这样流量处理的逻辑只需要实现一遍，限流、熔断等过滤器在网关和边车上可以通用。

业务请求只经过数据平面，不经过控制平面。转发规则保存在边车的内存中，控制平面短暂不可用时，边车仍可以按照已有的规则转发请求，只是无法感知新的实例和规则变化。

## 边车注入

要让业务服务无感知地接入网格，首先要解决的是如何将边车加入到 Pod 中。如果由开发人员在每个 Deployment 中手动添加，不仅繁琐，后续升级边车版本时也要逐个修改。

服务网格普遍使用 Kubernetes 的 [Mutating Webhook](https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/) 来实现自动注入。工作负载提交到 API Server 后，在写入 etcd 之前会先发送给 Webhook，由 Webhook 修改后返回。

在 EaseMesh 中，只需要在 Deployment 上添加注解，声明其对应的服务名称：

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: restaurant
  annotations:
    mesh.megaease.com/service-name: restaurant
    mesh.megaease.com/application-port: "8080"
spec:
  # 与普通的 Deployment 相同
```

Operator 识别到 `service-name` 注解后，会对 Pod 模板做以下修改：

1. 添加名为 `initializer` 的 Init 容器，将 EaseAgent 的 jar 包复制到共享卷中，并生成边车的配置文件，写入服务名称、应用端口、健康检查地址等信息。
2. 添加名为 `easemesh-sidecar` 的边车容器，读取上一步生成的配置启动。
3. 给业务容器挂载 EaseAgent 所在的共享卷，并设置环境变量 `JAVA_TOOL_OPTIONS`，JVM 启动时会自动加载 EaseAgent。

```bash
JAVA_TOOL_OPTIONS=" -javaagent:/agent-volume/easeagent.jar -Deaseagent.log.conf=/agent-volume/log4j2.xml "
```

业务镜像不需要做任何修改。但要注意的是，如果业务容器原本就设置了 `JAVA_TOOL_OPTIONS`，注入时会被直接覆盖，原有的 JVM 参数需要换到启动命令等其他地方。

Istio 的注入方式与此类似，区别在于 Istio 修改的是 Pod，而 EaseMesh 修改的是 Deployment、StatefulSet 等工作负载。修改工作负载的好处是通过 `kubectl get deployment` 就能看到注入后的完整内容，缺点是实际内容与 Git 仓库中的 YAML 不一致，使用 GitOps 工具时需要忽略这部分差异。

### 启动与退出顺序

边车作为普通容器注入时，与业务容器之间没有严格的启动顺序。业务服务先启动完成，而边车还没有就绪，此时发出的请求就会失败。退出时也是如此，边车先于业务容器退出，尚未处理完的请求就无法继续调用下游服务。

Kubernetes 从 1.28 版本开始提供[原生的 Sidecar 容器](../kubernetes/pod.md)，并在 1.33 版本正式稳定。原生 Sidecar 先于业务容器启动，在业务容器退出之后才终止，比较好地解决了上述问题。Istio 和 Linkerd 都已支持这种方式，EaseMesh 目前注入的仍是普通容器，业务服务需要对启动阶段的调用失败进行重试。

## 流量接管

边车注入后，还需要让业务服务的流量经过边车，这是服务网格实现中最关键的一步。

### 基于 iptables 的透明拦截

Istio 的 Sidecar 模式默认使用 iptables 拦截流量。Pod 内的容器共享同一个网络命名空间，Istio 通过 Init 容器或 CNI 插件在其中写入 iptables 规则，将流量重定向到 Envoy：

- 出口流量重定向到 Envoy 的 15001 端口。
- 入口流量重定向到 Envoy 的 15006 端口。
- Envoy 以 UID 1337 运行，它自己发出的流量不再重定向，避免形成死循环。

这种方式对应用完全透明，与语言和框架无关，应用也很难绕过代理。代价是需要 `NET_ADMIN` 等权限来修改网络规则，并且所有的 TCP 流量都会被拦截，包括访问数据库和缓存的流量，遇到特殊的协议时还需要单独配置排除规则。

### 基于服务发现的接管

EaseMesh 没有使用 iptables，而是利用了 Spring Cloud 应用本身的服务发现机制。Spring Cloud 应用在调用其他服务之前，会先从注册中心查询对方的地址，只要让注册中心返回边车的地址，流量自然就会经过边车。

为此，EaseMesh 的边车实现了 Eureka、Consul 和 Nacos 的接口，应用只需要将注册中心的地址指向本地的边车。以 Eureka 为例：

```yaml
eureka:
  client:
    serviceUrl:
      defaultZone: http://127.0.0.1:13009/mesh/eureka
```

边车监听了三个端口，13001 处理入口流量，13002 处理出口流量，13009 提供注册发现接口。假设订单服务要调用餐厅服务，整个过程如下图所示。

![订单服务从本地边车查询到的餐厅服务地址是 127.0.0.1:13002，请求经过双方的边车后到达餐厅服务](images/easemesh-traffic-hosting.png)

1. 餐厅服务的边车将实例注册到控制平面，注册的地址是 Pod IP 加上边车的入口端口，即 `10.0.2.8:13001`，而不是应用自己的端口。
2. 订单服务向本地边车查询餐厅服务，边车返回的地址固定为 `127.0.0.1:13002`，也就是自己的出口端口。
3. 订单服务以为 `127.0.0.1:13002` 就是餐厅服务的实例，向其发起调用。EaseAgent 会在请求头中加上 `X-Mesh-Rpc-Service: restaurant`，标明真正要访问的服务。
4. 边车根据请求头找到餐厅服务，从真实的实例列表中选择一个，将请求转发到 `10.0.2.8:13001`。
5. 餐厅服务的边车收到请求，经过限流等处理后，转发给本地的应用端口。

对于订单服务来说，每个服务都只有一个实例，Spring Cloud 自带的客户端负载均衡仍在工作，但没有选择的余地，真正的负载均衡由边车完成。这样就避免了两套负载均衡互相干扰的问题。

这种方式不需要特殊的网络权限，也不影响数据库等中间件的流量，出现问题时查看注册中心返回的地址就能判断流量是否经过边车。但它依赖应用主动配合，如果代码中写死了对方的 IP 地址，请求就会绕过边车。因此它适合用来做流量治理，不能作为强制的安全边界。

对于没有使用注册中心的服务，EaseMesh 提供了一个 CoreDNS 插件，解析网格内的服务域名时返回本地边车的地址，边车再根据请求的 `Host` 识别目标服务，思路与上面是一致的。

两种接管方式的对比如下：

| 对比项 | iptables 拦截 | 服务发现接管 |
| --- | --- | --- |
| 应用改动 | 无 | 修改注册中心地址 |
| 语言限制 | 无 | 需要兼容注册中心或 DNS 接入方式 |
| 网络权限 | 需要 | 不需要 |
| 接管范围 | 默认所有 TCP 流量 | 服务之间的 HTTP 调用 |
| 能否绕过 | 较难 | 直接访问 IP 即可绕过 |

## 服务注册与健康检查

在传统的 Spring Cloud 架构中，实例的注册和心跳由应用中的客户端完成。EaseMesh 将这部分工作交给了边车，应用发来的注册请求只做格式校验，真正写入控制平面的是边车生成的实例信息。

边车在入口和出口都准备好之后才会注册实例，避免实例已经对外可见，边车却还不能处理请求。注册之后，边车按以下方式维护实例的状态：

1. 边车默认每 5 秒访问一次应用的健康检查地址 `http://localhost:9900/health`，该端口由 EaseAgent 提供。返回 200 时，更新控制平面中该实例的心跳时间。
2. 控制平面的 Leader 节点定期检查所有实例，超过两个心跳周期没有更新的，将其标记为 `OUT_OF_SERVICE`，其他边车不再向其转发请求。
3. 心跳恢复后，实例重新标记为 `UP`。
4. 超过 20 分钟没有心跳的，删除实例记录。

按照默认配置，实例异常后大约需要 10 到 15 秒才会被摘除。这段时间内仍会有请求发往异常实例，需要依靠超时、重试和熔断来兜底。心跳周期也不宜设置得过短，否则在实例数量较多时，会给控制平面的 etcd 带来较大的写入压力，网络稍有抖动也容易造成误判。

默认的健康检查只能说明 Java 进程还在运行，不代表业务可用。如果需要更准确的判断，可以通过 `mesh.megaease.com/alive-probe-url` 注解换成业务自己的健康检查接口。

## 配置下发

治理规则修改后，需要及时同步到所有的边车。Istio 的做法是由 Istiod 监听 Kubernetes 中的资源变化，计算出每个 Envoy 需要的配置，再通过 xDS 协议推送过去。

EaseMesh 则直接使用了 etcd 的监听机制。边车以 Secondary 角色加入控制平面所在的 Easegress 集群，不参与 Raft 选举，通过监听 etcd 获取数据的变化，实例的注册信息和心跳也由边车直接写入。各类数据按照固定的前缀保存，例如：

```bash
/mesh/tenants/                # 租户
/mesh/service-canary/         # 灰度规则
/mesh/traffic-targets/        # 跨租户访问规则
/mesh/cert/service-cert/      # 服务实例的证书
```

当实例上下线或者规则发生变化时，边车重新生成转发规则并替换旧的规则，不需要重启。短时间内有多个变化时，边车会将其合并处理。比如一次滚动更新中有 20 个 Pod 先后就绪，边车不必严格地重建 20 次，减少了不必要的开销。

### 控制配置范围

如果每个边车都为全部服务生成转发规则，边车的内存会随着服务数量增长。假设有 200 个服务，一个只调用两三个下游的服务，它的边车也要维护其余近 200 个服务的规则。

EaseMesh 使用**租户**来划分范围，一个租户对应一个业务域。边车只为同一租户、全局租户 `global` 以及授权访问的服务生成转发规则，公共服务可以放到全局租户中供所有服务访问。如果上述 200 个服务平均分到 10 个租户中，每个边车就只需要维护约 20 个服务的规则。

不过租户的过滤是在边车本地完成的，边车监听的仍是所有服务实例的前缀，任何一个实例变化都会通知到全部边车。这种实现比较简单，在规模较大时，etcd 的监听和读取压力会成为瓶颈。

Istio 默认会将所有服务的配置下发给每个 Envoy，规模较大时需要通过 [Sidecar 资源](https://istio.io/latest/docs/reference/config/networking/sidecar/)来限制范围。

## 流量治理

### 过滤器管道

边车收到请求后，会依次经过一组过滤器进行处理，Easegress 将其称为 Pipeline。出口和入口的处理步骤有所不同：

- **出口**：灰度标记 -> Mock（可选） -> 负载均衡与转发，转发过程中执行超时、重试和熔断。
- **入口**：限流 -> 转发给本地应用。

限流保护的是被调用方，需要统计来自所有调用方的请求，因此放在入口。重试和熔断则要放在出口，熔断后请求在调用方本地就直接返回，不会再占用网络和对方的资源，重试时也可以选择其他的实例。

虽然熔断和重试在调用方执行，但规则是由被调用方声明的。比如下面是餐厅服务的规则：

```yaml
apiVersion: mesh.megaease.com/v2alpha1
kind: Resilience
metadata:
  name: restaurant
spec:
  timeLimiter:
    timeout: 500ms
  retry:
    maxAttempts: 3
    waitDuration: 100ms
  circuitBreaker:
    slidingWindowType: COUNT_BASED
    slidingWindowSize: 100
    failureRateThreshold: 50
    waitDurationInOpenState: 30s
  failureCodes: [500, 503, 504]
```

规则下发后，所有调用餐厅服务的边车都会按此执行。餐厅服务的开发人员最清楚自己的接口能承受多大的压力、多久应该返回，由他们统一声明，不用再与每个调用方分别约定。

其中 `maxAttempts` 包含首次调用，设置为 3 表示最多重试两次。重试对整个服务生效，边车并不知道某个接口是否幂等，对于创建订单、扣款这类接口，需要先在业务中做好[幂等](../traffic/resilience.md#幂等)，再开启重试。各项参数如何确定，可以参考[容错设计](../traffic/resilience.md)。

### 全链路灰度

灰度发布时经常会遇到一个新功能涉及多个服务的情况。假设外卖系统的调用链路是订单服务、餐厅服务、配送服务，现在要给 Android 用户增加超时送优惠券的功能，需要餐厅服务和配送服务同时升级。如果只按比例分流，请求可能进入新版的餐厅服务，之后又调用了旧版的配送服务，功能就不完整了。

EaseMesh 使用 ServiceCanary 来描述一次灰度，可以同时包含多个服务：

```yaml
apiVersion: mesh.megaease.com/v2alpha1
kind: ServiceCanary
metadata:
  name: refund-android
spec:
  priority: 5
  selector:
    matchServices: [restaurant, delivery]
    matchInstanceLabels:
      release: refund-android
  trafficRules:
    headers:
      X-Phone-Os:
        exact: Android
```

灰度版本使用单独的 Deployment 部署，并通过注解 `mesh.megaease.com/service-labels: release=refund-android` 给实例打上标签。

![普通流量经过订单、餐厅、配送服务的主版本，Android 流量经过餐厅和配送服务的灰度版本](images/easemesh-service-canary.png)

请求的处理过程如下：

1. 请求带有 `X-Phone-Os: Android`，匹配到灰度规则，边车为其加上请求头 `X-Mesh-Service-Canary: refund-android`。
2. 边车同时匹配 `X-Phone-Os` 和灰度标记，将请求转发给带有 `release: refund-android` 标签的餐厅服务实例。
3. 餐厅服务调用配送服务时，EaseAgent 将收到的这两个请求头带到新的请求中。
4. 餐厅服务的边车根据请求头，继续选择灰度版本的配送服务。

这里的第 3 步只靠边车是无法完成的。边车能看到餐厅服务收到的请求和发出的请求，但一个服务会同时处理很多请求，边车无法判断发出的请求是由哪一个收到的请求触发的，只有应用内部才知道它们之间的关系。在 Istio 中，这部分需要业务代码或者链路追踪的 SDK 来传递请求头，EaseMesh 则由 EaseAgent 自动完成，需要传递哪些请求头由边车定期通知给 EaseAgent。

同时存在多个灰度时，还需要保证它们之间互不影响，EaseMesh 做了以下约定：

- 一个请求最多只属于一个灰度，标记一旦写入，在整条链路上都不会再改变。
- 请求同时匹配多个灰度时，选择 `priority` 数值最小的，数值相同则按名称排序。
- 灰度实例只接收匹配的流量，普通流量不会进入灰度实例。
- 灰度没有可用的实例时，请求回退到主版本。

最后一条需要特别注意。如果灰度版本与主版本的接口不兼容，回退后可能会出现错误，发布时应保证接口向前兼容，并监控灰度实例的数量。

### 影子服务

在灰度的基础上，EaseMesh 还实现了影子服务，用于在生产环境中进行测试和[全链路压测](../../common-design/testing/load.md)。

创建 ShadowService 后，EaseMesh 会复制一份原服务的 Deployment，并自动创建对应的灰度规则，带有 `X-Mesh-Shadow: shadow` 请求头的流量会进入影子服务，其他流量不受影响。

```yaml
apiVersion: mesh.megaease.com/v2alpha1
kind: ShadowService
metadata:
  name: shadow-restaurant
spec:
  serviceName: restaurant
  namespace: takeaway
  trafficHeaderValue: shadow
  mysql:
    uris: "jdbc:mysql://shadow-mysql:3306/restaurant"
    userName: "shadow"
    password: "******"
```

流量隔离之后，还要考虑数据的隔离。上面的 `mysql` 用来将影子服务的数据库替换为影子库，Redis、Kafka、RabbitMQ 和 Elasticsearch 也支持同样的替换。如果没有配置，影子服务会继续使用原来的数据库，压测产生的数据就会写入生产库，使用前务必逐个确认。

## 安全通信

服务网格中的安全通信主要使用 mTLS，即通信双方互相验证证书。证书的签发、分发和轮换由控制平面负责，加解密由边车完成，业务服务之间仍然使用普通的 HTTP。

EaseMesh 通过 `mtlsMode` 控制是否启用 mTLS，设置为 `strict` 时启用。启用后，控制平面的 Leader 节点生成自签名的根证书，再为每个服务实例签发证书，保存到 etcd 中。边车监听到证书变化后重新加载，之后边车之间的通信就会切换为 HTTPS。证书到期后，由控制平面自动重新签发。目前控制平面和边车中已有相关实现，但 EaseMesh 的文档仍将 mTLS 标注为开发中，在生产环境使用前需要充分验证。

这里与 Istio 有一个明显的区别。Istio 的私钥在 Pod 内生成，只将证书签名请求发送给 Istiod，私钥不会离开 Pod。EaseMesh 的私钥由控制平面生成，并随证书一起保存在 etcd 中，实现上更加简单，但 etcd 一旦泄露，所有实例的私钥也会随之泄露，因此必须严格限制控制平面的访问权限。

在访问控制方面，EaseMesh 默认只允许同一租户内的服务互相访问，跨租户访问需要通过 TrafficTarget 声明，可以限制到具体的路径和方法。结合前面流量接管的方式来看，这种限制主要用于防止误调用，如果需要强制隔离，还应配合 Kubernetes 的 [NetworkPolicy](../kubernetes/network.md) 使用。

## 可观测性

所有的服务间流量都经过边车，因此边车很适合用来统计请求量、错误率和延迟等指标，且不同语言的服务可以使用统一的口径。但正如上一篇提到的，边车看不到应用内部的情况。

EaseMesh 将边车与 EaseAgent 结合了起来，由 EaseAgent 收集应用内部的数据：

- **指标**：HTTP 接口、JDBC、Redis、Kafka、RabbitMQ 的吞吐量和延迟，以及 JVM 的内存和 GC 情况。
- **调用链**：遵循 Zipkin 的 B3 规范，覆盖 HTTP 调用、SQL 执行、缓存访问和消息收发。
- **日志**：记录访问日志，并在应用日志中加入调用链信息，便于关联查询。

比如订单接口的响应时间从 100 ms 上升到 800 ms，从边车的指标可以看出是餐厅服务变慢了，再通过 EaseAgent 收集的调用链，可以进一步定位到是其中的一条 SQL 执行了 600 ms。关于指标、日志和调用链如何整合，可以参考[全栈监控架构](../observability/monitoring.md)。

字节码增强的方式也有其局限，它只适用于 Java，且需要跟随框架的版本进行适配。对于其他语言的服务，可以使用 OpenTelemetry 的 SDK 来补充应用内部的数据。

## 总结

从 EaseMesh 的实现可以看出，服务网格的设计主要围绕以下几个问题展开：

| 问题 | EaseMesh | Istio Sidecar 模式 |
| --- | --- | --- |
| 边车注入 | Webhook 修改工作负载 | Webhook 修改 Pod |
| 流量接管 | 兼容注册中心接口，返回边车地址 | iptables 重定向 |
| 配置下发 | 边车监听 etcd | Istiod 通过 xDS 推送 |
| 请求头传递 | EaseAgent 自动传递 | 业务代码或 SDK 传递 |
| 应用内部观测 | EaseAgent | 需要额外接入 |

两者的取舍来自不同的目标。Istio 面向的是通用场景，要兼容各种语言和协议，因此选择在网络层拦截流量。EaseMesh 面向的是存量的 Spring Cloud 应用，因此选择兼容其已有的注册中心，并借助 Java Agent 深入到应用内部，以牺牲一部分通用性为代价，换取更低的迁移成本和更完整的观测数据。
