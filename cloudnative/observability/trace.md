# 链路追踪

在单体应用中，一次请求通常只经过一个进程，遇到问题时，通过日志和监控指标基本可以定位原因。

拆分成微服务之后，一个请求可能需要经过网关、订单服务、库存服务、支付服务、缓存和数据库等多个组件。如果请求出现异常或者响应缓慢，只看单个服务的日志，很难还原请求的完整执行过程，也很难判断问题发生在哪个环节。

链路追踪（Distributed Tracing）会记录一次请求经过的服务、调用顺序和执行耗时，将它们还原成一条完整的调用链路。基于这些数据，可以：

- 定位慢请求，分析时间消耗在哪个服务。
- 定位错误，查看异常是由哪个下游调用引起的。
- 分析服务之间的依赖关系，生成调用拓扑。
- 聚合请求量、错误率、响应时间等指标。

记录调用关系的原理并不复杂，难点主要在工程上。采集数据不能明显拖慢业务，埋点也不能要求每个团队都去大量修改代码，同时又要覆盖足够多的服务。2010 年，Google 在 [Dapper 论文](https://research.google.com/archive/papers/dapper-2010-1.pdf)中介绍了内部使用的链路追踪系统，后来的大多数系统都受到了它的影响。Dapper 的设计目标主要有三点：

- **低开销**：不能因为增加链路追踪而明显影响业务性能。
- **对应用透明**：尽量通过公共组件完成埋点，减少业务改造。
- **广泛覆盖**：只有大部分服务都接入后，才能还原完整链路。

## 基本原理

### Trace 和 Span

链路追踪使用 Trace 和 Span 来描述一次请求的执行过程。

- **Trace**：表示一次完整的请求链路。
- **Span**：表示链路中的一次操作，比如一次 HTTP 请求、一次 RPC 调用、一次数据库查询。

一次请求通常会产生多个 Span，它们之间通过父子关系关联起来，组成一棵追踪树。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/dapper_trace_spans.png)

图：Trace 和 Span（图片来源于 [Dapper 论文](https://research.google.com/archive/papers/dapper-2010-1.pdf)）

每个 Span 通常包含以下信息：

| 字段 | 含义 |
| --- | --- |
| TraceID | 整条链路的 ID。同一次请求产生的 Span 使用相同的 TraceID |
| SpanID | 当前 Span 的 ID |
| ParentSpanID | 父 Span 的 ID。入口 Span 没有父节点 |
| Name | 当前操作名称，比如 `GET /users/{id}`、`SELECT orders` |
| StartTime | Span 开始时间 |
| Duration | Span 执行耗时 |
| Kind | Span 类型，比如 Server、Client、Producer、Consumer |
| Attributes | Span 属性，比如 HTTP 状态码、请求路径、数据库类型 |
| Events | Span 执行期间发生的事件，比如异常信息 |
| Status | Span 执行状态 |

以 HTTP 请求为例，服务端收到请求时会生成一个 Server Span。如果处理过程中需要调用下游服务，就再生成一个 Client Span，下游服务收到请求后，又会生成新的 Server Span。它们的 TraceID 相同，再根据 ParentSpanID 逐级关联，就可以还原出完整的调用关系。

### 上下文传递

各个服务分别生成自己的 Span，要将它们关联起来，就需要在调用时将 TraceID 和 SpanID 一起传递给下游，这个过程称为上下文传递。

HTTP 请求通常使用 [W3C Trace Context](https://www.w3.org/TR/trace-context/) 规范，由调用方在请求头中写入 `traceparent`：

```text
traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01
```

`traceparent` 由四部分组成：

```text
版本号-TraceID-ParentSpanID-标志位
```

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/tracing_w3c_context.png)

除了 `traceparent`，请求中还可以携带另外两个相关的请求头，下面是一个完整的示例：

```http
GET /api/orders/12345 HTTP/1.1
Host: order-service
User-Agent: inventory-service/1.0
Content-Type: application/json
traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01
tracestate: vendorname=opaque-value
baggage: tenant.id=shop-01,app.version=1.2.0
```

- `traceparent`：传递 TraceID、上游 SpanID 和采样标记，是还原链路所必需的。
- `tracestate`：传递各个链路追踪系统自定义的状态信息。
- `baggage`：传递租户、区域、版本等业务属性，由单独的 [W3C Baggage](https://www.w3.org/TR/baggage/) 规范定义。它会随着请求不断向下游传递，因此不要放入 Token、密码、个人信息等敏感数据，也不要放入过多字段。

下游服务收到请求后，会读取 `traceparent`，使用相同的 TraceID 创建自己的 Span，并把上游的 SpanID 记录为 ParentSpanID。继续调用其他服务时，再把当前的 SpanID 写入新的 `traceparent`，传递给下一跳服务。

上下文只要在其中一个环节中断，后面的 Span 就无法关联到原来的链路上。除了 HTTP 调用，使用消息队列时需要将上下文写入消息头，在应用内部将任务提交到线程池时，也需要将上下文传递给执行任务的线程。

## 实现规范：OpenTelemetry

### 从 Dapper 到 OpenTelemetry

Dapper 提出了链路追踪的核心思想，但它只是一篇论文，并没有规定如何埋点、如何传递上下文以及如何上报数据。因此早期的链路追踪系统大多各自实现一套 SDK、上下文格式和上报协议，应用一旦接入了其中一种，再想更换就需要修改代码。

为了统一标准，后来先后出现了 OpenTracing 和 OpenCensus 两个项目，两者又在 2019 年合并为 OpenTelemetry。

| 项目 | 重点 | 说明 |
| --- | --- | --- |
| OpenTracing | API 规范 | 主要定义应用如何创建 Span、设置 Tag、注入和提取上下文，但不提供完整 SDK 实现 |
| OpenCensus | SDK 和数据采集 | 提供 API、SDK、上下文传播、Stats 等能力，同时覆盖 Trace 和 Metrics |
| OpenTelemetry | 统一标准 | 由 OpenTracing 和 OpenCensus 合并而来，统一 API、SDK、语义约定、Collector 和 OTLP |

[OpenTelemetry](https://opentelemetry.io/docs/) 是 CNCF 下的可观测性项目，将应用埋点、上下文传递、数据处理和数据导出统一到了一套规范中。应用只需要按照 OpenTelemetry 接入一次，后端可以选择 Tempo、Jaeger、SkyWalking、Elastic APM 等系统，后续更换时也不用修改业务代码。

### OpenTelemetry 的核心组件

OpenTelemetry 主要包含以下部分：

| 组件 | 作用 |
| --- | --- |
| API | 定义创建 Span、Metric、Log 的接口 |
| SDK | API 的具体实现，负责采样、处理和导出数据 |
| Instrumentation | 针对 Web 框架、数据库、RPC 等组件的自动埋点 |
| Collector | 接收、处理并转发遥测数据 |
| OTLP | OpenTelemetry Protocol，用于传输 Metrics、Logs、Traces |

对于 Java、Python 等语言，可以通过 Agent 或 OpenTelemetry Operator 自动注入。Go 通常使用 SDK 和 middleware，在 HTTP、gRPC 等入口统一创建 Span。

### OTLP 与 Collector

OpenTelemetry 使用 [OTLP](https://opentelemetry.io/docs/specs/otlp/) 传输数据。OTLP 支持两种常见方式：

| 协议 | 默认端口 | 说明 |
| --- | --- | --- |
| OTLP/gRPC | 4317 | 使用 gRPC 传输 Protobuf 数据 |
| OTLP/HTTP | 4318 | 使用 HTTP 传输 Protobuf 或 JSON 数据 |

应用可以直接将数据发送到存储后端，也可以先发送到 OpenTelemetry Collector，再由它转发。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/tracing-workflow.jpg)

实际工程中通常会采用后一种方式。批量发送、重试、过滤和采样等逻辑由 Collector 统一处理，更换存储后端时，也只需要修改 Collector 的配置。它的处理过程大致如下：

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/tracing-collector.jpg)

- **Receiver**：接收 OTLP、Jaeger、Zipkin 等协议的数据。
- **Processor**：对数据做批量处理、过滤、属性变换和采样。
- **Exporter**：将数据写入 Tempo、Jaeger、Zipkin 等后端。

## 数据采集与处理

### 采集方式

一次请求会经过不同语言编写的服务，调用 HTTP、RPC、数据库和消息队列等组件。如果要求开发人员在每个调用点手工记录 Span，不仅工作量很大，也很难保证各个服务的采集方式一致。因此实际使用中，会尽量在公共的位置统一采集，根据采集位置的不同，大致可以分为以下几类。

#### 基于服务的追踪

基于服务的追踪（Service-Based Tracing）在应用进程中创建 Span，再通过独立的数据通道发送到 Collector 或存储后端。这是目前最常见的实现方式。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/service-based-tracing.png)

在应用中创建 Span 主要有两种方式：

| 方式 | 说明 | 适用场景 |
| --- | --- | --- |
| SDK 手工埋点 | 在代码中主动创建 Span，并记录业务属性和事件 | 核心业务流程、公共组件、自定义中间件 |
| Agent 自动埋点 | 在应用启动时注入 Agent，自动拦截框架和公共库 | HTTP、RPC、数据库访问等通用调用 |

自动埋点接入成本低，可以快速覆盖大部分服务，手工埋点则能够记录更具体的业务语义。比如一次支付请求，Agent 可以自动采集 HTTP 请求和数据库查询，但检查账户余额、执行风控规则、扣减余额等步骤，需要应用自行增加 Span 才能看到。

基于服务的追踪不依赖业务日志，数据更完整，也可以采集应用内部操作。代价是应用需要引入 SDK 或 Agent，并额外消耗一定的 CPU、内存和网络资源。

#### 基于日志的追踪

基于日志的追踪（Log-Based Tracing）将 TraceID、SpanID、ParentSpanID 等信息写入业务日志，再通过日志采集器汇总到存储后端。后端根据这些字段还原调用关系。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/log-based-tracing.png)

这种方式可以复用已有的日志采集链路，额外开销较小。但它依赖于日志的归集过程，如果日志发生延迟或者丢失，还原出来的链路也就不完整了。

因此，在[日志](./logging.md#结构化日志)中记录 TraceID 和 SpanID，更适合用来将链路和日志关联起来，而不是作为唯一的链路数据来源。

#### 基于代理的追踪

基于代理的追踪（Proxy-Based Tracing）在服务通信链路中增加代理，由代理记录请求的入口、出口、耗时和状态。Service Mesh 中的 Sidecar Proxy 就属于这种方式。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/proxy-based-tracing.png)

代理位于服务之间的网络路径上，因此不需要修改应用代码，也不依赖具体编程语言。对于 HTTP、gRPC 等网络调用，可以比较方便地生成服务调用拓扑。

不过，代理只能看到经过它的网络请求，无法知道应用内部执行了哪些业务逻辑。而且应用同时在处理很多请求，代理无法判断某个发出的请求是由哪个收到的请求触发的，因此仍然需要应用传递上下文，才能将上下游的 Span 关联起来。

#### eBPF

近几年也出现了使用 eBPF 采集链路数据的方案。它通过内核或者用户态探针观测网络请求和部分应用调用，不需要在每个服务中安装 Agent。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/ebpf-based-tracing.png)

eBPF 适合快速补充服务拓扑和基础调用数据，但能够采集到的语义取决于协议、运行时和具体实现。对于关键业务流程，通常仍然需要配合 SDK 或 Agent。

实际工程中，这几种方式通常会组合使用。先通过自动埋点覆盖常见框架，再通过 SDK 补充关键业务的 Span，对于不方便修改的服务，则可以通过代理或者 eBPF 补充基础的调用关系。

### 采样

一个请求会产生多个 Span，每个 Span 还包含属性、事件等信息，请求量比较大时，保存所有链路的网络传输和存储成本都很高。而大部分请求都是正常的，它们的链路也很相似，因此通常只保留其中的一部分，这就是采样。根据做决定的时机，采样可以分为头部采样和尾部采样。

#### 头部采样

头部采样（Head Sampling）在请求进入系统时就决定是否采集。

比如配置 10% 的采样率，入口服务会按照 TraceID 做采样判断，并将采样结果通过 `traceparent` 传递给下游。这样同一条链路中的 Span 会一起保留或者一起丢弃。

头部采样实现简单，资源消耗也比较低。但在请求刚进入系统时，还不知道它最后是否会发生异常，因此有可能丢掉一些出现次数很少的错误链路，而这些链路往往正是排查问题时最需要的。

#### 尾部采样

尾部采样（Tail Sampling）先收集一条链路中的 Span，再根据整条链路的执行情况决定是否保留。比如可以配置以下规则：

- 保留所有发生错误的链路。
- 保留响应时间超过 1s 的链路。
- 保留部分正常请求。
- 提高核心业务接口的采样比例。

尾部采样保留的数据更有价值，代价是 Collector 需要在内存中暂存 Span，等待整条链路结束。使用多个 Collector 实例时，还需要将同一条链路的 Span 发送到同一个实例，否则 Collector 就无法看到完整的链路。

### 数据存储

链路数据的查询方式和日志有所不同，主要是根据 TraceID 查找一条完整的链路，或者根据服务名、响应时间、状态等属性进行过滤，不需要对内容做全文检索，因此通常会写入专门的存储后端。

比如 Tempo 和 [Loki](./logging.md#loki) 的思路类似，将链路数据写入对象存储，通过 TraceID 或者 TraceQL 查询。Jaeger、SkyWalking 等系统则可以使用 Elasticsearch、BanyanDB 等存储后端。选择时主要考虑数据量、查询方式、保留时间和已有的技术栈。

### 指标拓展

除了查看单条链路，还可以对 Span 做聚合分析，生成请求数量、错误率和响应时间等指标。常见的指标包括：

| 指标 | 说明 |
| --- | --- |
| QPS | 服务、实例或者接口的请求数量 |
| 错误率 | 请求失败比例，可以用来分析服务可用性 |
| 响应时间 | 请求处理耗时，可以进一步统计 P50、P95、P99 |
| TopN | 调用量最大、响应最慢、错误最多的服务或者接口 |

根据 Span 之间的调用关系，还可以生成服务拓扑图，用来展示服务之间的依赖关系、调用量和响应时间。

如果先采样再统计，得到的指标就只能代表被采样的请求。因此在 Collector 中，通常会先根据全部的 Span 生成指标，再进行尾部采样。如果使用的是头部采样，未被采样的请求没有上报，这部分指标就只适合用来分析趋势，不能代替应用主动暴露的指标。

## 工程实践

在实际选型时，除了链路数据的存储后端，还需要考虑采集、分析和展示，因此通常会选择一整套方案。常见的有 Grafana 技术栈和 SkyWalking 技术栈。

| 技术栈 | 采集方式 | 分析与存储 | 展示 | 特点 |
| --- | --- | --- | --- | --- |
| Grafana | OpenTelemetry SDK / Agent、Alloy、Beyla | Alloy、Tempo、Mimir / Prometheus、Loki | Grafana | 开放标准优先，适合将 Metrics、Logs、Traces 放在一个 Grafana 入口下展示 |
| SkyWalking | SkyWalking Agent、OpenTelemetry | OAP Server、BanyanDB / Elasticsearch | SkyWalking UI | 一体化 APM 方案，Agent、分析、拓扑、UI 都比较完整 |

### Grafana 技术栈

Grafana 技术栈由多个独立的组件组合而成。应用通过 OpenTelemetry 埋点和上报数据，由 Grafana Alloy 或 OpenTelemetry Collector 采集和处理，写入 Tempo，最后通过 Grafana 查询和展示。

[Grafana Alloy](https://grafana.com/docs/alloy/latest/introduction/) 是 Grafana Labs 开源的 OpenTelemetry Collector 发行版。它兼容 OpenTelemetry Collector 的组件体系，同时支持 Prometheus、Loki、Tempo 等 Grafana 技术栈。

整体架构如下：

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/grafana-tracing.png)

这套架构大致分为三层：

- **请求流向**：用户请求经过 API 网关、服务 A、服务 B、数据库等组件。服务之间通过 Trace Context 传递 TraceID 和 SpanID。
- **Trace 上报**：应用通过 OpenTelemetry SDK 或自动埋点生成 Span，并通过 OTLP 上报到 Alloy 或 OpenTelemetry Collector。Grafana Beyla 也可以作为 eBPF 自动采集的补充方案。
- **存储与展示**：链路写入 Tempo，日志写入 Loki，根据 Span 生成的指标写入 Mimir 或者兼容 Prometheus 的存储，最后由 Grafana 统一查询和展示。

Alloy 在接收到链路数据后，还可以根据 Span 生成两类指标：

- **Span Metrics**：请求数量、错误数量、响应时间分布等指标。
- **Service Graph**：服务之间的调用关系。

日志中记录了 TraceID 之后，就可以在 Grafana 中从链路跳转到日志，也可以从日志反查完整的链路。排查问题时，通常先通过指标发现某个接口的响应时间或者错误率异常，再找到相应的链路，确定是哪个服务出现了问题，最后查看这个服务的日志，分析具体的原因。

当服务规模增加时，可以将 Alloy 分成 Agent 和 Gateway 两层。Agent 靠近应用部署，负责接收和批量转发，Gateway 则集中处理过滤、采样和数据导出。

```text
Application -> Alloy Agent -> Alloy Gateway -> Tempo
```

如果启用了尾部采样，Agent 还需要按照 TraceID，将同一条链路的数据发送到同一个 Gateway 实例。

### SkyWalking 技术栈

和 Grafana 技术栈不同，SkyWalking 是一套一体化的 APM 系统，Agent、数据分析、存储和 UI 都由同一个项目提供。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/skywalking-tracing.png)

SkyWalking 的核心组件包括：

| 组件 | 作用 |
| --- | --- |
| SkyWalking Agent | 注入到应用进程中，自动采集 HTTP、RPC、数据库等调用，并负责 Trace Context 传递 |
| OAP Server | 接收 Trace 数据，完成分析、聚合、服务拓扑计算等工作 |
| BanyanDB / Elasticsearch | 存储 Trace、指标和拓扑数据 |
| SkyWalking UI | 查询 Trace、查看服务拓扑和调用指标 |

SkyWalking Agent 在应用中自动创建 Span，并上报给 OAP Server。OAP Server 对数据进行分析和聚合后，写入 BanyanDB 或者 Elasticsearch，SkyWalking UI 再通过 OAP Server 查询，展示调用链、服务拓扑和指标。

由于各个部分都由同一套系统提供，SkyWalking 部署和接入起来比较方便，尤其是 Java 应用，挂载 Agent 后就可以得到链路、拓扑和指标。相应的代价是，如果已经在使用 Prometheus、Loki、Grafana 等组件，就需要额外考虑如何与现有的指标和日志关联。另外，SkyWalking Agent 默认使用自己的 [`sw8`](https://skywalking.apache.org/docs/main/latest/en/api/x-process-propagation-headers-v3/) 请求头传递上下文，如果一部分服务使用 SkyWalking Agent，另一部分使用 OpenTelemetry，链路就会在两者之间断开。

### 落地注意事项

探活请求的频率很高，但对排查问题的价值较低，可以在 Collector 或者后端分析层中过滤掉常见的探活路径：

```text
/health
/healthz
/ready
/live
/metrics
/actuator/health
```

Span 的名称也需要控制。比如 HTTP 请求的 Span 应该命名为 `GET /users/{id}`，而不是 `GET /users/12345`。如果将用户 ID、订单 ID 等取值非常多的内容写入 Span 名称或者指标的标签，根据 Span 生成的指标数量就会急剧增加，给存储和查询带来压力。这类信息可以放在 Span 的属性中，需要时再根据属性查询。

链路追踪可以定位到某个响应缓慢的 Span，但无法说明这段时间具体消耗在了哪些函数上。如果需要继续分析函数耗时、CPU 使用、内存分配等问题，可以再结合 Profiling 工具。
