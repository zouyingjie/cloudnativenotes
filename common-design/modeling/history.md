# DBMS 的演进

本篇我们回顾数据库的发展历程，看看关系型数据库、NoSQL、NewSQL 以及云上数据库分别是在什么背景下出现的。理解这些演进脉络，能够帮助我们在做数据建模和技术选型时少一些“工具崇拜”，多一些对业务约束、数据规模和一致性要求的判断。

## 数据库的发展历史

### 1960 年代：数据库的诞生

早在 1960 年代，IBM 为了支持阿波罗计划，和北美航空公司等合作开发了 [IMS](https://www.ibm.com/history/information-management-system)，用来管理飞船上数以百万计的零部件。

IMS 引入了**代码与数据分离**的思想。以前，数据在文件中是如何组织的，如何从文件中读写这些数据，都需要开发者自己在程序中处理。有了 IMS 以后，这些工作就可以交给数据库来完成了。

不过，IMS 采用的是层次模型，数据按照上下级关系组织成一棵树。开发者要访问其中一条记录，仍然需要了解这棵树的结构，知道沿着哪条路径才能找到它。

### 1970 年代：关系型数据库的诞生

1970 年，IBM 的研究员 E. F. Codd 发表了 [A Relational Model of Data for Large Shared Data Banks](https://research.ibm.com/publications/a-relational-model-of-data-for-large-shared-data-banks)，提出了关系模型（Relational Model）。

在关系模型中，我们可以用一张张二维表来描述数据以及数据之间的关系。查询时，只需要告诉数据库我们需要哪些数据，至于先访问哪张表、通过什么路径找到这些数据，就交给数据库来决定了。

此后，IBM 的 [System R](https://www.ibm.com/history/relational-database) 和加州大学伯克利分校的 [INGRES](https://dsf.berkeley.edu/papers/ERL/erl96.html) 相继诞生。我们现在使用的 SQL 就是在研发 System R 的过程中发展起来的。INGRES 在许多大学得到应用，后来也发展出了商业版本。1979 年，Oracle 的前身 RSI 发布了其第一个商用版本 [Oracle V2](https://docs.oracle.com/en/database/oracle/oracle-database/19/cncpt/introduction-to-oracle-database.html)。

### 1980 年代：关系型数据库的普及

1980 年代，IBM 发布了 DB2 数据库，与此同时还有 Sybase、Informix 等商业产品进入市场，推动着关系型数据库的普及。

在 1980 年代末、1990 年代初，有一股面向对象数据库设计的浪潮，旨在克服关系型数据库和面向对象编程语言之间的不匹配。我们在程序中可以通过一个对象的引用访问另一个对象，保存到关系型数据库中时，往往需要将这些对象拆开，分别存储到几张表中，读取时再将它们组装起来。

1986 年，伯克利分校在 INGRES 之后启动了 POSTGRES 项目，允许用户自己定义数据类型、操作符和索引方法。它是 [PostgreSQL](https://www.postgresql.org/docs/current/history.html) 的前身。

### 1990 年代：事务处理与开源数据库

1990 年代初，IBM 研究院的 C. Mohan 等人发表了 ARIES 系列论文，研究数据库的并发控制和事务恢复问题。

1. [ARIES/KVL](https://www.vldb.org/conf/1990/P392.PDF)（1990）提出了键值粒度的锁管理机制，使多个事务能够并发访问 B+ 树索引，同时又能避免幻读。

2. [ARIES](https://cs.stanford.edu/people/chrismre/cs345/rl/aries.pdf)（1992）提出了一套基于预写日志（Write-Ahead Logging，WAL）的事务恢复算法。数据库崩溃后，通过分析、重做和撤销三个阶段来恢复数据，从而保证事务的原子性和持久性，即 ACID 中的 A 和 D。

3. [ARIES/IM](https://dl.acm.org/doi/10.1145/130283.130338)（1992）提出了高并发索引管理方法，使 B+ 树在进行页分裂、合并等结构调整时依然可以被并发访问，同时支持基于 WAL 的故障恢复。

1990 年代中期，开源数据库项目兴起。1994 年，Andrew Yu 和 Jolly Chen 给 POSTGRES 增加了 SQL 解释器，随后以 Postgres95 的名字对外发布。[MySQL](https://www.mysql.com/news-and-events/events/mysql-30th/mysql_30_year_timeline_poster.pdf) 在 1995 年发布了第一个版本。1996 年，Postgres95 改名为 PostgreSQL。

### 2000 年代：互联网推动数据库革新

随着互联网应用的访问量和数据量迅速增长，单靠增加数据库服务器的 CPU、内存和磁盘，越来越难满足以下几方面的需求。

- **高可用和高性能**。数据库要能应付访问高峰时大量的读写请求，部分机器发生故障时也要能继续提供服务。
- **数据量**。比如 Google 抓取的网页，光是把这些网页存储下来就需要大量的机器，还要不断地更新网页、建立索引。
- **数据模型**。有些应用只需要根据一个 Key 读写一个 Value，有些应用存储的是文档，每篇文档的字段又各不相同。

### NoSQL 的崛起

2006 年，Google 发表了 [Bigtable](https://www.usenix.org/legacy/event/osdi06/tech/chang/chang_html/index.html) 论文，介绍了 Google 内部用来存储和管理海量结构化数据的分布式存储系统。

论文中的 Webtable 将 URL 中的域名倒过来作为行键的一部分。比如将 `www.cnn.com` 写成 `com.cnn.www`，同一个域名下的网页就可以排在一起。网页内容和其他网页指向它的链接文本分别存放在不同的列族中。每次抓取到这个网页的新内容，就以抓取时间作为时间戳保存一个新的版本。

2007 年，Amazon 发表了 [Dynamo](https://www.allthingsdistributed.com/files/amazon-dynamo-sosp2007.pdf) 论文，介绍了其内部使用的高可用键值存储系统。为了在部分机器发生故障时仍然能够接受写入，Dynamo 允许一份数据的多个副本暂时不一致，之后再通过版本合并等方式达到最终一致。

我们通常将键值存储、文档存储、列族存储、图数据库等非关系型数据存储系统统称为 NoSQL（Not Only SQL）。除了 Bigtable 和 Dynamo，还有后来的 HBase、Cassandra、MongoDB、Elasticsearch、Redis 等。

### NewSQL 的诞生

Bigtable 支持单行事务。如果需要在一个事务中修改多行数据，开发者就得在 Bigtable 之上自己实现跨行事务。

许多企业应用仍然需要关系型数据库提供的 SQL 和 ACID 事务，同时又希望获得类似 NoSQL 的可扩展性。2011 年，Matthew Aslett 将试图同时满足这些需求的一类关系型数据库称为 NewSQL。

2012 年，Google 发表了 [Spanner](https://www.usenix.org/system/files/conference/osdi12/osdi12-final-16.pdf) 论文。当时，Google 内部有些应用的数据模型比较复杂，还在不断变化，使用 Bigtable 开发起来很不方便。还有些应用需要跨数据中心的同步复制。Spanner 在设计之初和 Bigtable 很像，后来逐渐增加了对关系型数据模型、SQL 查询和分布式事务的支持。

2016 年，Andrew Pavlo 和 Matthew Aslett 在 [What’s Really New with NewSQL?](https://sigmodrecord.org/publications/sigmodRecord/1606/pdfs/07_forum_Pavlo.pdf) 一文中，将当时的 NewSQL 数据库分为三类。

**1. 全新架构的数据库**

Spanner、TiDB 和 OceanBase 都属于这一类。这些数据库支持跨节点的并发控制，通过多副本复制来容忍节点故障。

数据库知道数据分布在哪些节点上，执行查询时可以将一部分计算放到数据所在的节点上，只返回计算结果，减少网络传输的数据量。

为了降低迁移成本，许多 NewSQL 数据库还兼容已有的数据库协议或 SQL 方言。

**2. 透明中间件**

各个节点独立运行 MySQL、PostgreSQL 等数据库，由中间件（Middleware）协调跨节点的查询和事务，整个集群作为一个逻辑数据库对外提供服务。有些产品还会在每个节点上部署一个代理程序（Shim），负责与 DBMS 交互。

论文中列举的产品有 MariaDB MaxScale、ScaleArc、ScaleBase 等。

**3. 云上数据库**

这类数据库针对云环境重新设计了存储和计算架构，典型代表有 [Amazon Aurora](https://www.amazon.science/publications/amazon-aurora-design-considerations-for-high-throughput-cloud-native-relational-databases) 和阿里云的 PolarDB。单纯将原有的 MySQL 实例托管到云上，不在这篇论文的分类范围内。

例如，Aurora 的主实例和多个只读实例共享同一份分布式存储。存储层负责数据复制，在 3 个可用区中保存 6 份副本。增加只读实例时，无需再为它单独复制一份完整的数据。
