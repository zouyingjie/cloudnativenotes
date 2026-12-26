# 全栈监控系统架构

前面几篇分别介绍了指标、日志和链路追踪。在实际的系统中，它们来自不同的地方，既有服务器和中间件，也有应用本身。从系统架构的角度，可以将监控的对象分为三层：

- **基础层**：对底层主机资源的监控。比如 CPU、GPU、内存、磁盘用量、磁盘 IO、网络 IO、系统日志等。

- **中间层**：对中间件的监控。比如 MySQL、Redis、ElasticSearch、Nginx 等中间件的关键指标。

- **应用层**：监控应用的指标。比如 JVM 指标、JDBC 指标、HTTP 的吞吐、响应时间和返回码分布等。当然也包括客户端的监控，比如移动客户端的性能监控。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/observability01.png)

分布式系统的架构和运维都比较复杂，一次故障往往会同时涉及多个层次。比如接口响应变慢，原因可能是应用本身的代码，也可能是数据库的慢查询，或者是服务器的磁盘 IO 达到了瓶颈。全栈监控系统将各层的指标、日志、追踪数据收集起来并相互关联，出现问题时才能顺着这些数据逐层定位。

> 一个分布式系统、一个自动化运维系统、或是一个Cloud Native的云化系统，最重要的事就是把监控系统做好，在把数据收集好的同时更重要的是把数据关联好。开发和运维才可能很快地定位故障，进而根据故障原因做出相应的（自动化）处置，将故障恢复或把故障控制在影响范围之内。 《左耳听风》

## 监控系统功能要求

一个好的监控系统，主要为两个场景服务：

1. **体检**

   - **容量管理**。提供一个全局的系统运行时数据监控大盘，可以让工程师团队知道是否需要增加机器或是其它资源。

   - **性能管理**。可以通过查看大盘，找到系统瓶颈，并有针对性的优化系统和相应代码。

2. **急诊**

   - **定位问题**。可以快速的暴露并找到问题的发生点，帮助技术人员诊断问题。

   - **性能分析**。当出现不预期的流量提升，可以快速的找到系统的瓶颈，并可以帮助开发人员深入代码。


围绕这两个场景，监控系统需要具备以下功能。

### 全栈监控

做到对基础、中间件和应用层的指标、日志、链路追踪的整体监控。

### 整体 SLA 分析

整体的 SLA 根据用户对 API 的访问情况计算，通常包括以下指标：

- **吞吐量**：M1，M5，M15 的吞吐量，即最近 1、5、15 分钟的 QPS。
- **响应时间**：P99 、P95 、P90、P75、P50 等延时时长。
- **错误率**：2XX、3XX、4XX、5XX 的各自占比；最近 1、5、15 分钟的 400、500 错误请求数。
- **Apdex（Application Performance Index）** 指标

![apdex](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/apdex.png =600x350)

[Apdex](https://en.wikipedia.org/wiki/Apdex) 是工业界用来衡量系统运行是否健康的指标，它规定有三种状态来描述用户的使用体验：

  - **满意（Satisfied）**：请求响应时间不超过某个阈值 T。
  - **可容忍（Tolerating）**：请求响应时间高于 T，但不超过可容忍值 F，通常 F = 4T。
  - **失望（Frustrated）**：请求响应时间大于可容忍值 F。

基于以上规定，Apdex 的计算公式如下：

```txt
// 满意的请求数加上可容忍的请求数的一半，除以总的请求数。
Apdex = (Satisfied count + Tolerating count / 2) / Total count
```

假设系统有 100 个请求，满意响应时间为 200ms。这 100 个请求中：

- 80 个请求响应时间小于 200ms，即满意的请求数为 80。
- 15 个请求响应时间在 200ms 到 800ms(4 * 200) 之间，即可容忍的请求数为 15。
- 5 个请求响应时间大于 800ms，即失望的请求数为 5。

那么 Apdex 的值为：

```txt
Apdex = (80 + 15 / 2) / 100 = 0.875
 ```

一般来说，Apdex 的值大于 0.9 时，用户体验良好；低于 0.8 时需要告警，并进行优化；低于 0.5 时，说明大部分用户的体验已经很差，需要立即处理。处理前应先确定影响范围，如果只是个别实例异常，可以将其摘除；如果是整体过载，摘除实例只会加重其他实例的压力，此时应该考虑扩容或者限流。

### 关联分析

收集到的数据如果各自独立，排查问题时就需要在多个系统之间来回切换，再根据时间和服务名逐一比对。因此监控系统需要将三层数据关联起来，并能够通过调用关系帮助定位故障的根因。

以一个报 500 的请求为例，通过链路追踪可以获取该请求的整个链路，以及链路中的所有服务、中间件和对应的服务器信息。查看其中的某个 Span 时，对应的日志和指标也能一并展示出来。

下图是 MegaEase Cloud 监控的一个微服务系统，从调用链的拓扑图中点击某个 Span，就可以查看与它关联的日志、请求、JDBC 等信息。

- 调用链拓扑图
  
![调用链拓扑](https://megaease.cn/imgs/docs/ease.monitor.feature.toplogy.en.png)


- Span 信息
  
![点击 Span 后关联的日志、请求、JDBC 信息](https://megaease.cn/imgs/docs/ease.monitor.feature.ex.service.en.png)


- Span 详情，包括日志、指标、请求、JDBC 等
  
![Span 详情](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/monitor-span-detail.jpg)

图片来自 [MegaEase 官网](https://megaease.cn/zh/docs/monitor/)

### 实时告警与自动处理

通过设置告警规则，当系统异常时能够及时发出告警。在此基础上，还要有一定的自动故障处理能力，比如自动扩缩容、限流、摘除异常实例等。

对于常见的指标，比如服务器的 CPU、内存、磁盘的用量，JVM 的 Memory、GC 等最好有默认的告警规则模板，每当有新的机器、服务上线时，能够自动生成告警规则。

### 系统容量与性能分析

通过对过去一段时间的监控数据分析，获取系统的 SLA、负载、容量使用等情况，为系统的容量规划提供参考依据。

## 监控系统技术架构

要实现上述功能，监控数据需要依次经过采集、传输与清洗、存储，最后用于展示和告警。

### 数据采集

数据采集通常会有一个客户端，与被采集的目标实例运行在一起，采集目标实例的运行指标、日志、追踪等信息，并将采集到的数据通过 API 进行暴露或者直接上报。

#### 指标全局字段

为了后续的关联分析，采集的数据需要标明来源等信息，通常需要以下全局字段：

| 字段 | 说明 |
| --- | --- |
| category | 指标分类，通常可以分为 infrastructure、platform、application 三类，即对应基础设施层、中间件层、应用层 |
| host_name | 采集客户端所在的主机名称 |
| host_ipv4 | 采集客户端所在的主机 IP |
| system | 被监控服务的系统名称（一般是所属的业务系统） |
| service | 被监控服务的服务名，最重要的一个字段，大盘需要根据该字段确定要查询的目标数据以及关联分析 |
| instance | 被监控服务的实例名称，一个服务通常会有多个实例，该字段用来标识具体的实例信息， 方便关联分析和故障定位 |
| type | 指标类型分类，更加细化的指标分类，比如 mysql、jvm、cpu、memory 等，可以基于该 type 将数据存储在不同的索引库中 |
| timestamp | 指标和日志产生的时间戳 |

通过这些字段，可以精确定位某个系统下的任意服务实例位于哪台机器上，也可以在监控系统中关联查询到具体实例的日志、指标、追踪等信息。


#### 基础层与中间件层采集

Linux 系统内核以及几乎所有的中间件都有运行时的统计信息，比如 Linux 的 `/proc` 目录、MySQL 的 Performance Schema 等，采集组件读取这些信息即可。

这一层已经有很多成熟的开源组件可以使用：

- **[Telegraf](https://github.com/influxdata/telegraf)**：一款开源的基于 Go 语言开发的指标采集软件，有众多的采集、处理和输出插件，基本能覆盖日常开发的指标采集需求。

- **[Elastic Beats](https://www.elastic.co/cn/beats)**：ElasticSearch 公司开发的一系列采集客户端。比如用于采集日志的 `Filebeat`；用于采集指标的 `Metricbeat`；用于采集网络数据的 `Packetbeat`。

- **[Prometheus Exporter](https://prometheus.io/docs/instrumenting/exporters/)**：围绕 Prometheus 开发的一系列 Exporter，会暴露指标采集 API，供 Prometheus 定时拉取。

- **[OpenTelemetry](https://opentelemetry.io/)**：由 CNCF 的 OpenTracing 和 Google/微软支持的 OpenCensus 合并而来，最初是为了实现链路追踪的标准化，后来逐渐演化为一套完整的可观测性解决方案。自 2019 年发布以来，逐渐成为了云原生领域可观测性数据收集的事实标准。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/otel-diagram.svg)


#### 应用层指标采集

应用层的指标采集要相对麻烦一些，不同语言实现的应用，采集方式往往也不一样。总体来看有以下三种方式：

- **应用 API 暴露**：由应用提供 API 对外暴露指标，比如 Spring Boot 应用的 `/actuator/prometheus`、Prometheus 默认拉取的 `/metrics`。使用这种方式时，要控制[指标标签](./metrics.md#指标的存储)的取值数量，避免数据量爆炸，对服务本身和监控系统造成影响。

- **SDK 采集上报**：将采集上报功能以 SDK 的形式集成到服务中。好处是灵活性高，可以最大程度满足自身的需求，代价是会对业务服务造成侵入。主流语言都有很多优秀的开源库，即使是自研，通常也是在其基础之上做进一步的封装。以笔者比较熟悉的 Java 生态为例，常用的开源库有：
	- [OSHI: Operating System and Hardware Information](https://github.com/oshi/oshi)：用来收集操作系统和硬件信息的 Java 开源库。
	- [Dropwizard Metrics](https://github.com/dropwizard/metrics)：用来测量 Java 应用的相关指标的开源库。
	- [opentelemetry-java](https://github.com/open-telemetry/opentelemetry-java)：OpenTelemetry 提供的 Java SDK。
  
- **无侵入式采集**：SDK 的方式需要应用添加依赖、修改配置，服务较多时推广起来比较慢。无侵入的方式则不需要修改应用的代码，常见的技术有：
	- **Java Agent**：Java 提供了字节码增强的能力，可以在应用启动时修改类的行为，从而加入采集逻辑。MegaEase 的 [EaseAgent](https://megaease.cn/zh/blog/2022/05/08/easeagent-observability-non-intrusive-observation-system/) 就是使用该技术实现的。

	- **Service Mesh Sidecar**：在 Service Mesh 架构下，可以将服务发现、流量调度、指标日志和分布式追踪收集等非业务性功能放到 Sidecar 中，从而避免对应用造成影响。MegaEase 的 [EaseMesh](https://megaease.cn/zh/blog/2021/08/24/a-spring-cloud-compatible-service-mesh/) 将 Java Agent 和 Sidecar 结合起来，Spring Cloud 应用不需要修改代码，就可以迁移到服务网格架构，并具备服务治理和可观测的能力，具体可以参考[服务网格的设计](../servicemesh/design.md)。

#### 采集端注意事项

- 监控系统和业务逻辑没有直接关系，业务系统不应该感知到监控系统的存在。更重要的是，采集端的资源占用要尽可能小，不能影响业务系统的正常运行。
  
- 尽可能对应用开发透明，比如优先使用上述提到的无侵入的方式采集应用的监控数据。
  
- 如果做不到无侵入，比如要使用 SDK 的方式，也要做到技术收口，采用切面编程的范式来实现，避免对业务逻辑造成影响。
  
- 采集数据的传输应该采用标准的协议，比如 HTTP、gRPC。
  
- 采集数据的格式应该采用标准的格式，比如 JSON、Protobuf 等，数据量较大时，尽量使用高效率的二进制协议。
  
- 如果条件允许，应该使用物理上的专用网络来隔离业务网络，避免对业务服务的访问造成影响。

### 数据传输与清洗

不同组件采集上来的数据，格式和字段往往不统一，写入存储之前还需要做一次清洗，将日志解析成结构化的数据，并补齐前面提到的全局字段。这个过程通常由两个组件完成：

- **数据总线**：对接所有的采集组件，同时作为数据的缓冲，避免流量高峰时压垮后面的存储系统。Kafka 非常适合担任这样一个角色。

- **数据 ETL**：从数据总线中读取数据，解析处理后写入到存储组件中。常用的开源组件有 Logstash、Fluentd、Vector 等，如果清洗需求比较复杂，也可以自研。

并不是所有数据都需要经过数据总线。日志的数据量大，又会随着请求量波动，最适合使用 Kafka 缓冲。指标如果由 Prometheus 直接拉取，链路数据如果由 [OpenTelemetry Collector](./trace.md#otlp-与-collector) 接收和处理，就可以不经过 Kafka，架构也更加简单。

#### 数据清洗注意事项

- 清洗组件要做到高性能、高可用。指标是周期性产生的，数据量比较稳定，而日志和链路的数据量和请求量直接相关，因此需要按照业务高峰时的数据量来评估处理能力。

- 清洗逻辑要尽量简单，不应该在清洗组件中做过多复杂的设计。

- 清洗组件必须是无状态的，能够支持水平扩展。

- 如果自研清洗组件，要尽量提升数据处理的效率，比如批量读取和写入，使用固定大小的缓冲区，避免频繁分配内存。

### 数据存储

指标、日志和链路的查询方式不同，通常会分别存储在不同的系统中。

| 数据 | 主要的查询方式 | 常用存储 |
| --- | --- | --- |
| [指标](./metrics.md#指标的存储) | 按时间范围聚合计算 | Prometheus、Mimir、VictoriaMetrics |
| [日志](./logging.md#方案选择) | 按服务、时间和关键字检索 | ElasticSearch、Loki |
| [链路](./trace.md#数据存储) | 按 TraceID 查询，或者按服务、耗时等属性过滤 | Tempo、Jaeger、SkyWalking |

数据分开存储之后，就需要依靠统一的字段来关联。指标、日志和链路使用相同的服务名和实例名，日志中再记录 TraceID，就可以从指标找到相应的链路，再从链路跳转到日志。

#### 存储注意事项

- 使用 ElasticSearch 时，根据数据量按天或者小时建立索引，避免单个索引过大，也方便按时间清理过期数据。

- 前面提到的全局字段需要能够直接用于查询，在 ElasticSearch 中应建立索引，在 Loki 中则选择其中取值较少的字段作为标签。

- ElasticSearch 和 Prometheus 对磁盘 IO 的要求较高，尽量使用 SSD，避免使用 NFS 等远程文件系统。

- 监控数据的数据量大，有效期短，可以考虑冷热分离。近期的热数据用于检索和告警，较早的冷数据归档到对象存储等成本较低的存储中。
  
- 根据业务的重要程度对日志分级，重要的日志需要有冗余，并满足异地容灾的要求。
  
- 根据业务的敏感程度，考虑数据的脱敏和归档安全。

### 数据展示

数据存储之后，需要以图表的形式展示出来，方便查看系统当前的状态。最常用的工具是 **Grafana**，它可以同时对接 Prometheus、ElasticSearch、Loki、Tempo 等多种数据源，社区也提供了大量现成的图表模板，大多数系统和中间件都可以直接使用。应用层的监控则通常需要根据业务自行设计。

一般需要展示以下内容：

- 总体系统健康和容量情况，包括：
  - 关键服务的健康状态
  - 系统的 SLA 指标，包括吞吐量、响应时间（P99、P95、P90、P75、P50）、错误率（2XX、3XX、4XX、5XX）。
  - 各种中间件的关键指标，比如 MySQL 的连接数、Redis 的内存碎片等。
  - 服务器基础资源的健康状态，比如 CPU、内存、磁盘、网络等。

- TopN 视图：包括最慢请求、最热请求、错误最多请求等。

![TopN 视图](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/topn01.png)

### 数据告警

监控大盘需要有人查看才能发现问题，因此还需要设置告警，在系统容量、性能达到瓶颈，或者某个组件出现问题时，及时通知相关人员处理。告警规则一般包括以下几类：

- **基础探活**：采用心跳机制，定期检查某个服务的连通性，当心跳检查失败时，触发告警。MegaEase 开源的 [EaseProbe](https://github.com/megaease/easeprobe) 就是这样一款探活工具。
  ![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/overview.png)

- **指标 - 持续时间 - 阈值**：当某个指标在一段时间内持续超过某个阈值时，触发告警。比如两分钟内 CPU 使用率持续超过 90%。
  
- **指标 - 持续时间 - 分位数 - 阈值**：当某个指标的分位数在一段时间内持续超过阈值时，触发告警。比如两分钟内 P99 持续超过 300ms。
  
- **指标 - 持续时间 - 函数 - 阈值**：对指标做聚合计算，当结果超过阈值时，触发告警。比如两分钟内的 JVM GC 次数（sum 函数计算）超过阈值。
  
- **日志 - 持续时间 - 关键词 - 匹配次数**：日志中的某个关键词在一段时间内出现的次数超过阈值时，触发告警，关键词需要支持精确匹配和正则匹配。

告警并不是越多越好。如果每天都有大量不需要处理的告警，真正重要的告警就很容易被忽略。因此在设置告警规则时，首先需要梳理出关键业务路径和非关键业务路径，并以此制定故障分级原则，关键业务的异常立即通知，其他的则可以降低通知的级别。在此基础上，再对如下关键指标设置告警：

- 各业务接口的失败率指标
- P99/P90/P50 指标
- 主机/服务实例的 CPU、内存、JVM 等基础资源指标
- 主机/服务实例的饱和度指标（磁盘容量、网络 IO、磁盘 IO）
- 各中间件关键指标

前面提到的组件大多提供了告警工具，通常可以满足需求，比如 [Prometheus Alertmanager](https://prometheus.io/docs/alerting/latest/overview/#alerting-overview)、[Elastic Alerting](https://www.elastic.co/cn/kibana/alerting) 和 [Grafana Alerting](https://grafana.com/docs/grafana/latest/alerting/)。服务较多时，还可以将关键指标整理成告警规则模板，每当有新服务上线时，自动创建相应的告警规则。

## 技术栈选择

如果全部采用开源组件，实现一个全栈监控系统可以参考以下技术栈：

| 环节 | 指标 | 日志 | 链路 |
| --- | --- | --- | --- |
| 采集 | Prometheus Exporter、[Telegraf](https://www.influxdata.com/time-series-platform/telegraf/) | [Filebeat](https://www.elastic.co/products/beats/filebeat)、[Fluentd](https://www.fluentd.org/)、[Vector](https://vector.dev/) | [OpenTelemetry](https://opentelemetry.io/)、[EaseAgent](https://github.com/megaease/easeagent) |
| 传输与清洗 | Prometheus 直接拉取 | [Kafka](https://kafka.apache.org/)、[Logstash](https://www.elastic.co/products/logstash)、Vector | OpenTelemetry Collector |
| 存储 | [Prometheus](https://prometheus.io/)、[Mimir](https://grafana.com/oss/mimir/) | [ElasticSearch](https://www.elastic.co/products/elasticsearch/)、[Loki](https://grafana.com/oss/loki/) | [Tempo](https://grafana.com/oss/tempo/)、[Jaeger](https://www.jaegertracing.io/) |
| 展示与告警 | [Grafana](https://grafana.com/)、Alertmanager | Grafana、Kibana | Grafana、Jaeger UI |

这些组件不需要一次全部引入。系统规模较小时，可以先使用 Prometheus 和 Grafana 建立起指标监控和告警，再集中采集日志。等服务拆分得比较多，仅靠日志难以还原调用过程时，再接入链路追踪。

各个组件也可以有不同的组合方式。下图是 MegaEase 的监控系统架构，它将指标、日志和链路数据统一写入 Kafka，清洗后将全量数据写入 ElasticSearch，用于检索和展示，将告警需要的数据写入时序数据库。这样各类数据的处理方式一致，也方便关联查询，相应地，对 Kafka 和 ElasticSearch 的容量要求也更高。

![MegaEase 的监控系统架构](https://megaease.cn/imgs/docs/ease.monitor.arch.zh.png)

图片来自 [MegaEase 官网](https://megaease.cn/zh/docs/monitor/)
