# NewSQL 工作原理

NewSQL 是一类面向联机事务处理（OLTP）的关系型数据库，在保留 SQL 和 ACID 事务的同时，通过增加节点来扩展数据库的处理能力。

本文放在一起介绍两条相关但不同的演进路线：Aurora、PolarDB MySQL 的共享存储架构，以及 TiDB、OceanBase 的分布式事务数据库架构。严格分类时，前两者通常归为云原生关系型数据库，不宜将本文介绍的所有产品都视为同一种 NewSQL 架构。

阅读架构图时，可以先关注三个问题：**谁执行 SQL，谁保存数据，写入由谁负责**。

| 本文讨论的架构 | SQL 执行 | 数据存储 | 写入如何扩展 |
| --- | --- | --- | --- |
| Aurora MySQL 一主多读 | 一个写实例、多个只读实例 | 计算实例共享分布式存储 | 增加只读实例主要扩展读取，不能据此推导出多点写入 |
| PolarDB MySQL 一主多读 | 主节点和只读节点 | 共享数据文件和日志 | 同样以主节点写入为主，读取可由只读节点分担 |
| TiDB 经典架构 | 独立的 TiDB Server | 各 TiKV 节点持有部分数据的副本 | 不同 Region 的 Leader 分散在不同节点上 |
| OceanBase 4.x 本地存储架构 | OBServer 同时执行 SQL 和存储数据 | 各 OBServer 持有 Tablet 所属日志流的副本 | 不同日志流的 Leader 分散在不同节点上 |

这里的“计算存储分离”和“Shared-Nothing”不是非此即彼的分类：前者说明计算与存储的职责和部署边界，后者说明节点是否共享内存、磁盘等资源。TiDB 就同时具备计算存储分离和存储节点间的 Shared-Nothing 特征。

下文使用官方文档的架构配图，并在图下说明来源；图片保存在本站，避免外链失效。不同版本和产品形态可能有不同实现，不能将一张经典架构图套用到所有新版本或云服务形态。

## 计算存储分离

在 Aurora MySQL 和 PolarDB MySQL 的一主多读架构中，计算节点负责解析、优化和执行 SQL，存储节点负责数据的持久化和多副本复制。主节点处理写入，只读节点分担查询。

传统 MySQL 主从复制中，主库和从库各自维护一份数据。假设主库有 2TB 的数据，增加两个完整的从库就需要额外存储 4TB 的数据。Aurora 和 PolarDB 的多个计算节点共享一份存储，增加只读节点时无需再复制整库数据。

### Aurora 的日志写入与数据页恢复

在 Amazon Aurora 中，主实例和只读实例共享一个[集群卷](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.Replication.html)（Cluster Volume）。每个实例都有自己的 Buffer Pool，只有在内存中找不到需要的页时，才向存储节点请求数据。

![Aurora 集群架构，一个写实例和两个读实例分布在三个可用区，共享同一个存储卷，写实例同步写入 6 份副本中的 4 份，并向读实例异步复制](./images/aurora-architecture.png)

图：Aurora 集群架构（图片来源于 [Aurora 官方文档](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.Overview.html)）

图中上半部分是计算层，负责 SQL、事务和缓存，下半部分是存储层，负责日志和数据页。主实例到只读实例之间的异步复制，用来更新只读实例内存中已经缓存的页，并不会再写入一份数据。

InnoDB 在内存中修改数据页，先将 [Redo Log](./innodb.md#redo-log-与-undo-log) 写入磁盘，稍后再将脏页写回磁盘。如果直接把磁盘换成远端存储，日志和脏页都要经过网络传输。

Aurora 的主实例只需将 Redo Log 发送给存储节点。[存储节点根据日志更新数据页](https://www.amazon.science/publications/amazon-aurora-design-considerations-for-high-throughput-cloud-native-relational-databases)，可以在后台完成，也可以等到读取这个页时再做。

[Aurora 的存储层](https://docs.aws.amazon.com/dms/latest/oracle-to-aurora-mysql-migration-playbook/chap-oracle-aurora-mysql.hadr.rac.html)将集群卷划分成许多段，每段数据在 3 个可用区中各有 2 份副本。主实例向 6 份副本发送日志，收到其中 4 份的持久化确认，就满足了这次写入的要求。即使一个可用区发生故障，剩下两个可用区的 4 份副本仍然可以完成写入。

### PolarDB 的物理复制与读写分离

PolarDB MySQL 的主节点和只读节点共享数据文件和 Redo Log，各个节点的 Buffer Pool 相互独立。

假设主节点和只读节点都缓存了第 15 页。主节点修改了这一页中的一条记录，提交事务后，日志已经写入了共享存储，但只读节点内存中的第 15 页可能还是原来的内容。

PolarDB 采用[异步物理复制](https://help.aliyun.com/zh/polardb/polardb-for-mysql/what-is-polardb-1)。只读节点从共享存储中读取并重放 Redo Log，更新内存中的数据页和事务信息。只读节点重放日志的进度，决定了它能读到哪些已经提交的修改。

![PolarDB 物理复制，主节点将 Redo Log 写入共享存储，只读节点从共享存储读取并重放日志，更新自己的 Buffer Pool](./images/polardb-physical-replication.png)

图：PolarDB 的物理复制（图片来源于 [PolarDB 官方文档](https://help.aliyun.com/zh/polardb/polardb-for-mysql/what-is-polardb-1)）

图中的红色虚线就是日志的路径。左侧主节点将 Redo Log 写入共享存储，右侧只读节点读取后重放，更新自己的 Buffer Pool。

PolarDB 的数据库代理在做读写分离时，可以根据日志序列号（Log Sequence Number，LSN）来选择执行查询的节点。以[会话一致性](https://help.aliyun.com/zh/polardb/polardb-for-mysql/user-guide/consistency-levels)为例，代理会记录当前会话最近一次写入的日志位置，称为 Session LSN。

假设 Session LSN 为 120，两个只读节点分别重放到了 115 和 125。这个会话接下来发起查询时，代理可以将查询发给第二个只读节点。第一个节点至少要重放到 120，才能满足这次查询的要求。

## Shared-Nothing 分布式数据库

在 **Shared-Nothing** 架构中，各个节点有自己的 CPU、内存和磁盘，通过网络交换数据。TiDB 和 OceanBase 可以将一张表的数据划分成若干部分，每一部分都有自己的主副本和从副本。不同部分的主副本分布在不同的节点上，多台机器就可以同时处理这张表的写入。

### TiDB

[TiDB 的经典架构](https://docs.pingcap.com/zh/tidb/stable/tidb-architecture/)同时采用了计算存储分离和 Shared-Nothing。SQL 层和存储层分开部署，存储层的各个 TiKV 节点使用各自的磁盘。

![TiDB 整体架构，应用通过 MySQL 协议连接 TiDB 集群，TiDB 从 PD 集群获取时间戳和数据位置，再访问由 TiKV 和 TiFlash 组成的存储集群](./images/tidb-architecture.png)

图：TiDB 整体架构（图片来源于 [TiDB 官方文档](https://docs.pingcap.com/zh/tidb/stable/tidb-architecture/)）

- **TiDB Server** 是无状态的 SQL 层，负责接受客户端连接，解析和优化 SQL，生成并执行分布式执行计划。
- **TiKV** 是分布式键值存储引擎，负责存储表记录和索引，提供多版本并发控制和事务支持。
- **PD（Placement Driver）** 管理集群的元数据，记录数据分布在哪些 TiKV 节点上，负责副本调度，并为事务分配全局时间戳。

图中的 **TiFlash** 是可选的列式存储引擎，用来加速分析型查询，下面主要介绍处理事务的 TiKV。

#### 数据的存储与复制

TiKV 将键值对按照键的顺序排列，整个键空间被划分成许多连续的区间，每个区间称为一个 [Region](https://docs.pingcap.com/zh/tidb/stable/tidb-storage/)。

一个 Region 通常有 3 个副本，分别存放在不同的 TiKV 节点上。副本之间通过 Raft 协议选出一个 Leader，由它处理写入请求，将日志复制给 Follower。假设 3 个副本都有投票权，当前任期的日志复制到包括 Leader 在内的 2 个副本上，就可以提交了。

一台 TiKV 服务器上可以有很多个 Region 的副本。它可以是 Region A 的 Leader，同时又是 Region B 的 Follower。

![TiKV 中 5 个 Region 的副本分布在 4 个实例上，Region 4 的 3 个副本组成一个 Raft Group](./images/tikv-region.png)

图：Region 在 TiKV 节点上的分布（图片来源于 [TiDB 官方文档](https://docs.pingcap.com/zh/tidb/stable/tidb-storage/)）

以图中的 Region 4 为例，它保存了键在 `[p-t]` 区间内的数据，3 个副本分别位于第 1、2、4 个 TiKV 实例上，组成一个 Raft Group。5 个 Region 各有自己的 Raft Group，独立地选举和复制日志。

随着数据量的增长，一个 Region 还可以分裂成两个 Region。PD 可以通过调度副本、转移 Leader 等方式，将存储和读写压力分散到不同的 TiKV 节点上。

#### 分布式查询

TiDB Server 收到一条 SQL 后，会根据执行计划确定需要访问的键的范围，找到对应的 Region，再将请求发往相应的 TiKV 节点。

比如执行 `SELECT COUNT(*) FROM t` 时，假设执行计划选择了全表扫描，表记录分布在 3 个 Region 中。TiDB 可以将[聚合运算下推到 TiKV](https://docs.pingcap.com/zh/tidb/stable/explain-aggregation/)，分别统计每个 Region 中的记录数。假设结果分别为 100 万、120 万和 80 万，TiDB Server 只需要将这三个数相加，就能得到总数 300 万，省去了传输 300 万条记录的开销。

各个 Region 使用同一个快照时间戳。即使开始扫描的时间有先有后，TiKV 也能通过 MVCC 读到同一个快照中的数据。

#### 跨 Region 的事务提交

在 TiDB 中，表记录和二级索引分别[编码成键值对](https://docs.pingcap.com/zh/tidb/stable/tidb-computing/)。假设表 `t` 的聚簇主键为整数列 `id`，另外还有一个普通索引 `(category_id, status, create_time)`。

假设一条记录的 `id` 为 20，`category_id` 为 7，`status` 为 0，创建时间为 T。省略表和索引的编号，表记录的键可以简写为 `20`，二级索引的键可以简写为 `(7, 0, T, 20)`。

```sql
UPDATE t SET status = 1 WHERE id = 20;
```

这条 SQL 只更新一行数据，存储层却要修改三个键。假设表记录在 Region A，两个索引项都在 Region B，那么 A 需要更新表记录，B 需要删除原来的索引项 `(7, 0, T, 20)`，再插入新的索引项 `(7, 1, T, 20)`。

![TiDB Server 协调跨 Region 的事务提交，Region A 修改表记录，Region B 更新二级索引，各 Region 内分别通过 Raft 复制日志](./images/tidb-transaction.svg)

Raft 保证了每个 Region 内多个副本的一致性。即使 A 的所有副本都同意写入，B 上仍然可能发生写冲突。为了保证表记录和索引一起提交或一起回滚，TiDB 在[乐观事务的两阶段提交](https://docs.pingcap.com/zh/tidb/stable/optimistic-transaction/)中按以下步骤协调两个 Region。

1. **预写（Prewrite）**。TiDB Server 从三个键中选定一个，用来存放[主锁](https://tikv.org/deep-dive/distributed-transaction/percolator/)（Primary Lock），再并行向 A 和 B 发送预写请求。TiKV 检查写冲突，写入尚未提交的新版本并加锁。假设选中的是 A 中的表记录，B 中的两把锁就都记录了 A 中主锁的位置。
2. **提交（Commit）**。预写全部成功后，TiDB Server 向 PD 申请一个提交时间戳，先在 A 中写入提交记录，释放主锁。此时整笔事务的提交结果就确定了，B 中的两个索引项可以异步提交。

假设 A 已经提交，TiDB Server 在通知 B 之前宕机了。其他事务访问 B 中的索引项时，如果遇到了尚未释放的锁，就可以根据锁中记录的位置，去 A 中查到这笔事务的提交记录，用同一个提交时间戳完成索引项的提交。

### OceanBase

OceanBase 4.x 将 SQL 引擎和存储引擎都部署在 OBServer 节点上。客户端通常通过 [OceanBase 数据库代理](https://www.oceanbase.com/docs/common-oceanbase-database-cn-1000000002013309)（ODP，也称为 OBProxy）访问集群。代理负责将请求转发给合适的 OBServer，SQL 的解析、优化和执行由 OBServer 完成。

![OceanBase 部署架构，客户端经过负载均衡访问一组 OBProxy，由 OBProxy 将请求转发到三个 Zone 中的 OBServer](./images/oceanbase-architecture.png)

图：OceanBase 的部署架构（图片来源于 [OceanBase 官方文档](https://www.oceanbase.com/docs/common-oceanbase-database-cn-1000000002013309)）

与 TiDB 的架构图对比，这里没有单独的 SQL 层和存储层，每个 OBServer 都同时承担这两项工作。OBServer 分布在多个 Zone 中，数据的多个副本也分别存放在不同的 Zone。在副本布局和仲裁条件满足要求时，一个 Zone 发生故障后，剩余副本可以通过选主继续提供服务；图中画了三个 Zone，并不意味着任意部署都能自动实现容灾。

如果查询需要的数据都在当前节点上，就可以在本地完成查询。如果数据分布在多个节点上，接收请求的 OBServer 可以将部分任务分配给其他 OBServer 执行，再将结果汇总后返回给客户端。

#### 数据分区与日志流

在 OceanBase 中，表和索引都可以划分成多个分区。每个分区在存储层都有一个对应的 [Tablet](https://www.oceanbase.com/docs/common-oceanbase-database-cn-1000000002359362)。多个 Tablet 可以归属于同一个**日志流（Log Stream，LS）**，共用一组有序的 Redo Log。

OceanBase 以[日志流](https://www.oceanbase.com/docs/common-oceanbase-database-cn-1000000001500533)为单位，通过 Paxos 协议在多个副本之间同步日志。同一个日志流中的 Tablet 也就有了相同的副本分布。一个日志流的 Leader 发生故障后，新选出的 Leader 会接管这个日志流中所有 Tablet 的写入。

#### 事务提交

日志流也是 OceanBase [事务提交的单位](https://www.oceanbase.com/docs/common-oceanbase-database-cn-1000000001573669)。假设一条 `UPDATE` 同时修改了表记录和全局索引，表记录和索引项分别存放在两个 Tablet 中。

- 两个 Tablet 属于同一个日志流时，表记录和索引项的修改可以通过同一组日志完成复制，事务可以采用一阶段提交。

- 两个 Tablet 分属不同的日志流时，每个日志流都要各自完成日志复制，还需要通过两阶段提交协议协调提交结果。即使两个日志流的 Leader 恰好在同一台 OBServer 上，它们仍然是两个独立的事务参与者。
