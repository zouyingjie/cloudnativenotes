# 指标

在指标领域，基于 Prometheus 的指标收集与存储，已经是事实上的标准，因此本节内容主要围绕 Prometheus 做简要的介绍。

## 指标的收集
Prometheus 整体架构如图，其通过 pull（拉取）的方式收集被监控对象的指标数据，并将其存储在 TSDB（时序数据库）中。再配合 Grafana 和 Alertmanager，实现数据的可视化和告警。

![Prometheus Architecture](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/prometheus-arch.png)

围绕指标的收集，Prometheus 使用 Exporter 作为系统与被监控对象之间的桥梁，由 Exporter 实现具体的指标收集并暴露 `/metrics` 接口，供 Prometheus 拉取。比如下面是 Node Exporter 收集主机 CPU 指标的示例：

```bash
$ curl http://127.0.0.1:9100/metrics | grep node_cpu_seconds_total
# TYPE node_cpu_seconds_total counter
node_cpu_seconds_total{cpu="0",mode="idle"} 20373.99
node_cpu_seconds_total{cpu="0",mode="iowait"} 83.54
node_cpu_seconds_total{cpu="0",mode="irq"} 0
node_cpu_seconds_total{cpu="0",mode="nice"} 8.43
node_cpu_seconds_total{cpu="0",mode="softirq"} 39.88
node_cpu_seconds_total{cpu="0",mode="steal"} 0
node_cpu_seconds_total{cpu="0",mode="system"} 541.81
node_cpu_seconds_total{cpu="0",mode="user"} 691.72

node_cpu_seconds_total{cpu="1",mode="idle"} 20385.7
node_cpu_seconds_total{cpu="1",mode="iowait"} 77.39
node_cpu_seconds_total{cpu="1",mode="irq"} 0
node_cpu_seconds_total{cpu="1",mode="nice"} 5.83
node_cpu_seconds_total{cpu="1",mode="softirq"} 52.55
node_cpu_seconds_total{cpu="1",mode="steal"} 0
node_cpu_seconds_total{cpu="1",mode="system"} 536.77
node_cpu_seconds_total{cpu="1",mode="user"} 677.49
```

目前围绕 Prometheus 已经有了大量的 Exporter，涵盖了常见的数据库、中间件、硬件等几乎所有需要收集的对象。

| 范围	| 常用 Exporter|
|---|---|
| 数据库	| MySQL Exporter、Redis Exporter、MongoDB Exporter、MSSQL Exporter 等 |
| 硬件	| Apcupsd Exporter、IoT Edison Exporter、IPMI Exporter、Node Exporter 等 |
| 消息队列	| Beanstalkd Exporter、Kafka Exporter、NSQ Exporter、RabbitMQ Exporter 等 |
| 存储	| Ceph Exporter、Gluster Exporter、HDFS Exporter、ScaleIO Exporter 等 |
| HTTP 服务	| Apache Exporter、HAProxy Exporter、Nginx Exporter 等 |
| API 服务	| AWS ECS Exporter、Docker Cloud Exporter、Docker Hub Exporter、GitHub Exporter 等 |
| 日志	| Fluentd Exporter、Grok Exporter 等 |
| 监控系统	| Collectd Exporter、Graphite Exporter、InfluxDB Exporter、Nagios Exporter、SNMP Exporter 等 |
| 其它	| Blackbox Exporter、JIRA Exporter、Jenkins Exporter、Confluence Exporter 等 |


## 指标的类型

监控系统中需要收集的指标可能有成千上万个，但指标类型（Metric Type）却是固定的。Prometheus 定义了如下四种指标类型。

### Counter 计数器

这是最好理解的指标类型，它只增不减，用来累计某个事件发生的总次数或者总量，比如 HTTP 请求总数、错误总数、网卡发送的总字节数等。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/prometheus-counter.png)

累计值本身的意义不大，更常用的是它在一段时间内的变化。比如 QPS 就是使用 `rate()` 函数，根据请求总数计算出来的。应用重启后计数器会从 0 重新开始，`rate()` 会自动处理这种情况。

```bash
# 最近 5 分钟内，平均每秒的 HTTP 请求数
rate(http_requests_total[5m])

# 请求量最大的 10 个时间序列
topk(10, rate(http_requests_total[5m]))
```

### Gauge 仪表盘

仪表盘主要用来展示系统当前的状态，数值可以增加，也可以减少。比如当前的内存使用量，生活中开车时的车速也属于此类指标。

此类指标都带有时间戳，收集后相当于对系统状态的采样集合。虽然单个值只代表当时的系统状态，但却可以根据这些数据做进一步的计算。比如 `delta()` 函数可以计算样本在一段时间内的变化情况，`predict_linear()` 函数可以对未来的值进行预测，用来预测磁盘的可用空间，从而提前预警。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/prometheus_guage.webp)

### Histogram 直方图

上述两种指标都是单个数值，直方图和接下来要介绍的 Summary 摘要则是统计类型的指标。直方图用来表示指标在不同区间的分布情况，比如上学时，按 90 ~ 100、80 ~ 89、70 ~ 79、60 ~ 69、60 以下等区间来统计成绩分布。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/prometheu_his.webp)

不同的是，Prometheus 的直方图只有上区间，没有下区间，各个区间的数据是累加的。以 `prometheus_http_request_duration_seconds_bucket` 为例，其代表请求耗时在不同区间的分布情况，le 为 0.1 代表耗时不超过 0.1s 的请求个数，le 为 0.4 则代表耗时不超过 0.4s 的请求个数，后者包含了前者。如果要得到耗时在 0.1s ~ 0.4s 之间的请求个数，需要将两者相减。


![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/prometheus_his.png)

根据直方图可以进一步计算出分位数和占比。`histogram_quantile()` 函数用来计算 P99、P50 等分位数，`histogram_fraction()` 函数则用来计算某个区间内的数据占比，比如耗时在 0.2s 以内的请求占多少。由于直方图只记录了每个区间的个数，计算出的分位数是一个估算值，区间划分得越细，结果越准确。

### Summary 摘要

Summary 也是统计数据的分布情况，但和直方图基于区间统计不同，它由应用直接计算出分位数，比如请求的 P90、P99。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/prometheus_summary.webp)


![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/prometheus_summary.png)

Summary 不需要事先划分区间，代价是计算会消耗应用的资源，并且多个实例的分位数[不能再聚合](https://prometheus.io/docs/practices/histograms/)。比如一个服务有 10 个实例，将各个实例的 P99 取平均值，得到的并不是整个服务的 P99。因此对于多实例的服务，通常优先使用直方图。

## 指标的存储

Prometheus 指标的格式如下：

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/prometheus-metrics-format.jpeg)


每个指标由四部分组成：

- **指标名**：表示这个指标是监控哪一方面的状态，比如 http_requests_total 表示请求数量，memory_usage 表示内存使用量等。
  
- **标签集合**：{<label1=v1>,<label2=v2>....}，用来区分指标的表示维度。比如响应是 200 的请求还是 500 的请求；A 服务器的指标还是 B 服务器的指标。

- **时间戳**：描述当前时间序列的时间，单位：毫秒。

- **样本值**：当前监控指标的具体数值。

指标名和标签集合共同确定一个时间序列，标签的取值每多一种，就会多出一个时间序列。因此不要将用户 ID、订单 ID 这类取值非常多的字段作为标签，否则很容易导致数据爆炸。

即使标签的数量比较合理，指标的数据量也不小。假设有一个 15 个节点的小型集群，每 5s 采集一次指标，仅 `node_memory_MemFree_bytes` 这一个指标，一天就要采集 `15（节点）* (3600 * 24 / 5)（一天采集次数）= 259,200` 条数据。如果每个节点有 1000 个时间序列，一天就会产生约 2.6 亿条数据，再加上运行在集群中的各个服务，数据量还会更大，这对存储提出了很大的挑战。

针对时序数据的特点，业界发展出了专门用来存储该类数据的时序数据库（Time-Series Database，简称 TSDB）。它将数据先保存在内存中，再批量写入磁盘，并通过数据压缩、定时删除等策略，尽可能地减少要存储的数据量。以 Prometheus 为例，压缩后平均每条数据只占用 [1 ~ 2 个字节](https://prometheus.io/docs/prometheus/latest/storage/)。

Prometheus 内置的时序数据库将数据保存在本机磁盘上，默认只保留 15 天。如果需要长期保存，或者单个 Prometheus 已经无法承载，可以通过远程写入的方式，将数据写入 Mimir、VictoriaMetrics、InfluxDB 等第三方存储。

## 指标的查询展示与告警

Prometheus 提供了 PromQL 作为查询语言，用来查询和处理监控数据。最简单的查询是根据指标名和标签过滤：

- `node_memory_MemFree_bytes` 查询某个指标的瞬态值。
- `node_memory_MemFree_bytes{instance="tk04"}` 根据过滤条件查询。
- `node_memory_MemFree_bytes{instance=~"tk.*"}` 根据正则表达式查询。

实际工作中，更多的是配合函数对数据做进一步处理。比如一个服务最常用的 QPS、错误率和 P99，可以分别使用下面的查询得到。

```bash
# 每个服务的 QPS
sum by (service) (rate(http_requests_total[5m]))

# 每个服务的错误率，即 5XX 请求的占比
sum by (service) (rate(http_requests_total{status=~"5.."}[5m]))
  / sum by (service) (rate(http_requests_total[5m]))

# 每个服务的 P99 响应时间
histogram_quantile(0.99, sum by (service, le) (rate(http_request_duration_seconds_bucket[5m])))
```

其中的指标名和标签名取决于应用如何暴露指标，需要根据实际情况调整。

Prometheus 提供了基本的图形界面，但其展示效果一般，因此官方更推荐使用 Grafana 作为可视化工具，它提供了比较完善的图表选项和 UI 操作，同时针对主流的组件，社区提供了大量的监控大盘模板，通常直接导入使用即可。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/250822-prometheus-monitor-k8s-node.png)


除了用于监控大盘展示，指标还需要用来做告警，及时发现系统异常。告警由两个组件配合完成，Prometheus 定期计算告警规则，满足条件时将告警发送给 Alertmanager，再由 Alertmanager 负责去重、分组、静默，并通过邮件、即时通讯工具等渠道发送通知。下面是一个告警规则的示例：

```yaml
groups:
  - name: node.rules
    rules:
      - alert: NodeMemoryUsageHigh
        expr: (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes) * 100 > 90
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "节点 {{ $labels.instance }} 内存使用率过高"
          description: "当前内存使用率为 {{ $value | printf \"%.1f\" }}%"
```

`expr` 是触发告警的条件，`for` 表示条件需要持续满足 5 分钟才会触发，避免短暂的波动产生大量告警。`labels` 中的 `severity` 可以用来区分告警的级别，Alertmanager 根据它将告警发送给不同的接收人。

如果告警规则或者大盘中的查询比较复杂，每次都重新计算会比较慢，还可以使用[记录规则](https://prometheus.io/docs/prometheus/latest/configuration/recording_rules/)（Recording Rule），由 Prometheus 定期计算，并将结果保存为一个新的指标，之后直接查询这个指标即可。
