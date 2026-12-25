# InnoDB 工作原理

InnoDB 是 MySQL 最主流的存储引擎，建表时[默认使用 InnoDB](https://dev.mysql.com/doc/refman/8.4/en/storage-engines.html)。MySQL Server 负责 SQL 的解析和优化，InnoDB 负责数据的读写、索引的维护和事务处理。

## 数据的存储

### 表空间与数据页

在 MySQL 8.4 的默认配置下，每张 InnoDB 表都有一个[独立表空间](https://dev.mysql.com/doc/refman/8.4/en/innodb-file-per-table-tablespaces.html)（File-Per-Table Tablespace），对应数据库目录下的一个 `.ibd` 文件。表中的数据和索引都存放在这个文件中。

InnoDB 以**页（Page）**为单位管理表空间，默认每页大小为 16KB。即使我们只需要读取一条 100 字节的记录，如果它所在的页没有缓存在内存中，InnoDB 也会将整个页读入内存。接下来再访问这个页中的其他记录，就可以直接从内存中读取了。

一个数据页除了存放记录，还要保存页号、前后两个页的页号、页目录等信息。每条记录也有自己的记录头。如果表中有允许为 NULL 的字段或者变长字段，还需要记录哪些字段为 NULL、变长字段占用了多少个字节等信息。

在默认的 [DYNAMIC 行格式](https://dev.mysql.com/doc/refman/8.4/en/innodb-row-format.html)下，如果一条记录太长，InnoDB 可以将较长的变长字段存放到其他页中，在原记录中保留一个 20 字节的指针。这些用来存放溢出数据的页称为**溢出页（Overflow Page）**。

### 页目录

在按主键组织的数据页中，每条记录的记录头里都有一个指向下一条记录的偏移量。通过这个偏移量，页内的记录按主键顺序串成了一个单向链表。

假设页中已经有了主键为 10 和 20 的两条记录。插入一条主键为 15 的记录时，可以直接使用页内的空闲空间，让 10 指向 15，15 再指向 20。这样就可以按主键顺序访问这三条记录，无需挪动原来的记录。

如果一页中有几百条记录，每次查找都得从头遍历这个链表，效率就比较低了。为此 InnoDB 又将记录分成若干组，将每组最后一条记录在页内的偏移量存放在**页目录（Page Directory）**中。查找时，先在页目录中做[二分查找](https://github.com/mysql/mysql-server/blob/8.4/storage/innobase/page/page0cur.cc#L388-L398)，确定记录所在的组，再从上一组的最后一条记录开始顺着链表往后找。

## 聚簇索引与二级索引

### B+ 树

InnoDB 使用页目录在一个页内查找记录。为了定位记录所在的页，InnoDB 还用专门的页来存放目录项，每个目录项中记录了键值和对应的子页页号。

![从第 4 页出发，按照主键范围找到第 15 页，再在页中找到主键为 20 的记录](./images/innodb-btree.svg)

图中第 4 页保存了 3 个目录项。查找主键为 20 的记录时，20 落在 `[10, 25)` 这个区间，沿着对应的目录项找到第 15 页，再通过页目录找到这条记录。

如果一个页存不下所有的目录项，就用多个页来存放，再给这几个页建一层目录。这些页按层组织成一棵 **B+ 树**。最上面的一页称为根节点（Root Node），最下面存放记录的页称为叶子节点（Leaf Node）。

叶子节点之间通过双向链表连接。比如查询主键在 15 到 30 之间的记录，在第 15 页中找到 15 和 20 后，沿着链表就可以接着读第 9 页，取出 25 和 30，读到 35 时结束。这里相邻的两个页在文件中未必挨在一起。

为了尽量将这些页放在一起，InnoDB 将连续的页划分成**区（Extent）**。在默认页大小下，连续的 64 个页组成一个区，大小为 1MB。每棵索引树的叶子节点和非叶子节点分别由两个**段（Segment）**管理。段较小时可以逐页分配空间，长大后再[按区分配](https://dev.mysql.com/doc/refman/8.4/en/innodb-file-space.html)。

### 聚簇索引

图中的 B+ 树按照主键来组织数据，叶子节点中存放的就是表中的记录。这种索引称为**聚簇索引（Clustered Index）**。InnoDB 做全表扫描时，扫描的就是聚簇索引的叶子节点。

如果建表时没有指定主键，InnoDB 会选取第一个所有列都为 `NOT NULL` 的唯一索引作为[聚簇索引](https://dev.mysql.com/doc/refman/8.4/en/innodb-index-types.html)。这样的索引也没有的话，InnoDB 会生成一个 6 字节的隐藏行 ID，用它来组织记录。

### 二级索引与回表

聚簇索引以外的索引称为**二级索引（Secondary Index）**，也叫辅助索引。

```sql
CREATE TABLE payment_order (
    id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    user_id     BIGINT UNSIGNED NOT NULL,
    amount      DECIMAL(12, 2) NOT NULL,
    status      TINYINT UNSIGNED NOT NULL COMMENT '0 待支付，1 支付成功，2 支付失败',
    create_time DATETIME NOT NULL,
    PRIMARY KEY (id),
    KEY idx_user_time (user_id, create_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
```

这张表有两棵 B+ 树。一棵是按主键 `id` 组织的聚簇索引，另一棵是按 `user_id` 和 `create_time` 建立的二级索引 `idx_user_time`。两棵树都存放在 `payment_order.ibd` 文件中。

假设四笔支付单在同一天创建，二级索引叶子节点中的记录按如下顺序排列。

| user_id | create_time | id |
| --- | --- | --- |
| 7 | 09:00:00 | 10 |
| 7 | 10:00:00 | 20 |
| 7 | 10:00:00 | 30 |
| 8 | 09:30:00 | 15 |

二级索引的记录中除了 `user_id` 和 `create_time`，还保存了主键 `id`。用户 7 在同一秒创建的两笔支付单，按主键 20、30 的顺序排列。

```sql
SELECT id, create_time, amount
FROM payment_order
WHERE user_id = 7
ORDER BY create_time DESC, id DESC
LIMIT 2;
```

假设 MySQL 选择了 `idx_user_time`，从用户 7 的最后一条记录往前读，依次拿到了 30 和 20。二级索引中没有金额，还需要拿着这两个主键分别到聚簇索引中去查，这个过程称为**回表**。

如果去掉 SQL 中的 `amount`，查询所需的字段在二级索引中就都有了，通常可以省去这两次回表。这就是**覆盖索引（Covering Index）**。

主键的长度也会影响二级索引的大小。假设一张有 1000 万行记录的表上有 5 个这样的二级索引，将 8 字节的 `BIGINT` 主键换成 16 字节的二进制 UUID，仅这 5 个索引的叶子记录中存放主键的部分，就要多占用 `(16 - 8) × 1000 万 × 5`，也就是 4 亿字节。

使用自增主键时，新记录通常会插入聚簇索引最右边的页。使用随机生成的 UUID 时，可能需要将分散在各处的页读入内存。如果要插入的页已经满了，整理后仍然放不下这条记录，就需要分配新的页，将一部分记录移过去，再修改上层的目录，这就是**页分裂（Page Split）**。顺序插入也会发生页分裂，不过[页的空间利用率](https://dev.mysql.com/doc/refman/8.4/en/innodb-physical-structure.html)通常要高一些。

### B+ 树的高度

一棵 B+ 树可以存放多少条记录，取决于树的高度、每个非叶子节点能存放多少个目录项，以及每个叶子节点能存放多少条记录。

假设一棵三层 B+ 树的根节点和第二层的每个节点各有 800 个目录项，叶子节点平均存放 32 条记录。这棵树有 `800 × 800` 个叶子节点，可以存放 `800 × 800 × 32 = 2048 万` 条记录。

如果记录较短，每个叶子节点平均能存放 128 条记录，在相同的树高和目录项数量下，就可以存放 `800 × 800 × 128 = 8192 万` 条记录。

## Buffer Pool

InnoDB 在内存中开辟了一块区域，用来缓存数据页、索引页等，称为[缓冲池（Buffer Pool）](https://dev.mysql.com/doc/refman/8.4/en/innodb-buffer-pool.html)。访问一个页时，可以根据表空间 ID 和页号在 Buffer Pool 中查找。如果找到了，就直接读取内存中的页。

这棵三层 B+ 树的根节点和第二层合计 801 个页，按每页 16KB 计算，只有 12.5MB 左右。如果这些页都缓存在 Buffer Pool 中，按主键查找一条记录时，就只有叶子页可能需要从磁盘中读取。即使 B+ 树再增加一层，只要新增的这一层也缓存在内存中，查询时就只多访问一个内存中的页。

回表 20 次也未必需要读 20 次磁盘。如果 20 条记录刚好在同一个叶子页上，第一次回表将这个页读入内存后，后面的 19 次都可以从内存中读取。

### 一次全表扫描的影响

LRU（Least Recently Used）是一种常用的[缓存淘汰算法](../../distributed-system-engineering/cache.md)。每次将刚刚访问过的数据放到链表的头部，空间不足时，从尾部淘汰最长时间没有访问过的数据。

假设 Buffer Pool 有 8GB，月底对账时需要从头到尾扫描一张 20GB 的表。按这种方式淘汰数据，一次全表扫描就可能把平时经常访问的页都挤出内存。

InnoDB 将 LRU 链表分为新区和旧区，默认旧区约占整个链表的 3/8。新读入的页先放到旧区的头部，也就是整个链表靠近中间的位置。

扫描一个页中的几十条记录时，短时间内会多次访问同一个页。为了避免这个页马上被移到新区，InnoDB 设置了一个时间间隔 [`innodb_old_blocks_time`](https://dev.mysql.com/doc/refman/8.4/en/innodb-performance-midpoint_insertion.html)，默认为 1000 毫秒。从第一次访问算起，在这个时间间隔内再次访问该页，它仍然留在链表的旧区。

全表扫描对缓冲池的影响可以通过两个[计数器](https://dev.mysql.com/doc/refman/8.4/en/server-status-variables.html#statvar_Innodb_buffer_pool_reads)来观察。

```sql
SHOW GLOBAL STATUS LIKE 'Innodb_buffer_pool_read_requests';
SHOW GLOBAL STATUS LIKE 'Innodb_buffer_pool_reads';
```

前者记录逻辑读请求的次数，后者记录在 Buffer Pool 中没有找到相应的页、需要从磁盘读取的次数。两个值都是整个实例的累计值。对比报表执行前、执行期间和执行结束后相同时间内的增量，可以判断报表跑完后，日常查询是否仍在频繁读盘。

## Redo Log 与 Undo Log

InnoDB 使用 Undo Log 记录撤销一次修改所需的信息，使用 Redo Log 记录对页所做的修改。在测试库的 `payment_order` 空表中插入两条记录。

```sql
INSERT INTO payment_order (id, user_id, amount, status, create_time)
VALUES (10, 7, 30.00, 1, '2025-07-01 09:00:00'),
       (20, 7, 80.00, 0, '2025-07-01 10:00:00');
COMMIT;
```

打开一个 MySQL 连接，记为 A。在 A 中修改第二条记录，暂不提交事务。

```sql
BEGIN;
UPDATE payment_order SET status = 1 WHERE id = 20 AND status = 0;
SELECT status FROM payment_order WHERE id = 20;
```

连接 A 查到的 `status` 已经变成了 1。InnoDB 找到主键为 20 的记录并加锁后，在 Buffer Pool 中修改了相应的页。内存中已经修改、尚未写回磁盘的页称为**脏页（Dirty Page）**。

### 回滚

```sql
ROLLBACK;
SELECT status FROM payment_order WHERE id = 20;
```

执行 `ROLLBACK` 后，`status` 又变回了 0。

假设主键为 10 和 20 的两条记录在同一个页中。A 修改 20 的同时，另一个事务修改了 10 并提交。如果回滚时丢掉整个页，就可能把另一个事务的修改也丢掉。

InnoDB 根据 [Undo Log](https://dev.mysql.com/doc/refman/8.4/en/innodb-undo-logs.html) 只撤销当前事务的修改。比如撤销这条 `UPDATE` 需要知道 `status` 原来的值，撤销 `INSERT` 则需要知道应该删除哪条记录。

### 崩溃恢复

在 A 中再次执行相同的修改并提交。

```sql
BEGIN;
UPDATE payment_order SET status = 1 WHERE id = 20 AND status = 0;
COMMIT;
```

事务提交时，InnoDB 无需立即将修改过的数据页写回磁盘。

如果 100 个事务各自修改同一页中的一条记录，每次提交都把这一页写回磁盘，就得反复写 100 次 16KB 的数据。如果记录分散在 100 个页上，又涉及大量的随机写。

InnoDB 将对页所做的修改记录在 [Redo Log](https://dev.mysql.com/doc/refman/8.4/en/innodb-redo-log.html) 中。这样，提交时就可以先将日志顺序写入磁盘，多个事务还可以合并在一起刷盘。在后台线程将脏页写回磁盘之前，同一个页可以被修改多次。

**脏页写回磁盘之前，记录该页相应修改的 Redo Log 必须先写入磁盘**。这就是[预写日志](https://dev.mysql.com/blog-archive/innodb-clone-and-page-tracking/)（Write-Ahead Logging，WAL）。一个事务还没有提交，它修改过的页也可能已经写回了磁盘。

宕机恢复时，InnoDB 需要处理两种情况。

- 事务已经提交，磁盘上的支付单还是待支付。根据 Redo Log 补上数据页中缺少的修改，就可以恢复到支付成功的状态。
- 事务执行到一半，修改后的页已经写回磁盘。即使磁盘上的状态已经变成了支付成功，[恢复时](https://dev.mysql.com/doc/refman/8.4/en/innodb-recovery.html)仍然要利用 Undo Log 回滚这个没有提交的事务。

Undo Log 本身也存放在页中。对于这里的普通持久化表，修改 Undo 页同样要记录 Redo Log，否则宕机时连回滚所需的信息也有可能丢失。

InnoDB 使用一个不断增长的日志序列号（Log Sequence Number，LSN）标记日志的位置。随着脏页陆续写回磁盘，InnoDB 可以向前推进**检查点（Checkpoint）**。检查点之前的修改已经反映到了磁盘上的数据页中，恢复时从检查点开始检查日志即可，这部分旧日志占用的空间也就可以重复使用了。

## Binlog 与两阶段提交

MySQL Server 使用 Binlog（Binary Log）进行[主从复制](../../distributed-system-theory/replication.md)。采用 ROW 格式时，Binlog 记录的是行的变化。即使同一条记录在主库和从库中位于不同的数据页，从库也可以应用这次修改。

开启 Binlog 后，MySQL Server 和 InnoDB 需要保证 Binlog 和 Redo Log 中记录的事务提交结果一致。

假设先让 InnoDB 提交，刚提交完，Binlog 还没写，主库就宕机了。重启后主库上是支付成功，从库却一直收不到这次修改。反过来，如果先写完 Binlog，InnoDB 又回滚了这笔事务，从库就可能比主库多出一笔支付成功的记录。

MySQL Server 和 InnoDB 通过**两阶段提交（Two-Phase Commit，2PC）**协调这两次写入。

1. InnoDB 将事务置于准备（Prepare）状态，记录恢复这笔事务所需的信息。这时事务还可以提交，也可以回滚。
2. MySQL Server 将这笔事务写入 Binlog，写入成功后通知 InnoDB 提交（Commit）事务。

假设数据库宕机时，事务处于 Prepare 状态。使用 MySQL 8.4 默认的持久化配置，[`innodb_flush_log_at_trx_commit`](https://dev.mysql.com/doc/refman/8.4/en/innodb-parameters.html#sysvar_innodb_flush_log_at_trx_commit) 和 [`sync_binlog`](https://dev.mysql.com/doc/refman/8.4/en/replication-options-binary-log.html#sysvar_sync_binlog) 均为 1，且磁盘能正确完成刷盘操作。

| 宕机时的情况 | 重启后的处理 |
| --- | --- |
| Binlog 中没有这笔完整的事务 | 回滚，支付单仍然为待支付 |
| Binlog 中已经有了这笔完整的事务，InnoDB 还没来得及完成提交 | 提交，支付单为支付成功 |

MySQL 在[恢复时](https://dev.mysql.com/doc/refman/8.4/en/binary-log.html)会从有效的 Binlog 中收集事务标识（XID），用它来判断这些准备好的内部事务[应该提交还是回滚](https://github.com/mysql/mysql-server/blob/8.4/sql/xa/recovery.cc#L217-L243)。

这两种情况下，客户端执行 `COMMIT` 时都可能收到连接断开的错误。仅凭这个错误，应用程序无法判断事务是否已经提交。

## MVCC 与一致读

再打开一个 MySQL 连接，记为 B。每轮实验开始前，先结束两个连接中的事务，然后在 A 中将 20 号支付单恢复为待支付并提交。

```sql
UPDATE payment_order SET status = 0 WHERE id = 20;
COMMIT;
```

两个连接都使用 InnoDB 默认的隔离级别[可重复读](https://dev.mysql.com/doc/refman/8.4/en/innodb-transaction-isolation-levels.html)（Repeatable Read，RR）。

| 执行顺序 | 连接 A | 连接 B |
| --- | --- | --- |
| 1 | `BEGIN;` | |
| 2 | | `BEGIN;` |
| 3 | | `UPDATE payment_order SET status = 1 WHERE id = 20 AND status = 0;` |
| 4 | `SELECT status FROM payment_order WHERE id = 20;` | |
| 5 | | `COMMIT;` |
| 6 | `SELECT status FROM payment_order WHERE id = 20;` | |
| 7 | `COMMIT;` | |

第 4 步中，B 已经修改了支付单，事务还没有提交。这时 A 不需要等 B 释放锁，就可以查到原来的状态 0。到了第 6 步，B 已经提交了，A 查到的仍然是 0。

### 记录的版本

在 InnoDB 的聚簇索引中，每条记录都包含两个与事务有关的[隐藏字段](https://dev.mysql.com/doc/refman/8.4/en/innodb-multi-versioning.html)。

- `DB_TRX_ID`，占 6 个字节，记录最后一次插入或修改这条记录的事务 ID。
- `DB_ROLL_PTR`，占 7 个字节，指向相应的 Undo Log 记录。

假设原来将支付单写成待支付的事务 ID 为 60，B 的事务 ID 为 80。B 修改支付状态后，聚簇索引中这条记录的 `status` 就变成了 1，`DB_TRX_ID` 也变成了 80。根据回滚指针找到相应的 Undo Log，就可以还原出事务 60 修改后的记录。如果这条记录被多次修改过，我们还可以按照同样的方法继续往前找。

![事务 80 修改了支付状态，连接 A 根据回滚指针找到 Undo Log，重建事务 60 写入的待支付版本](./images/innodb-version.svg)

同一条记录可以有多个版本，读数据时根据需要选取相应的版本，这就是**多版本并发控制（Multi-Version Concurrency Control，MVCC）**。

### Read View

InnoDB 通过读视图（Read View）来判断一条记录的哪个版本对当前事务可见。

第 4 步中，A 第一次执行普通的 `SELECT` 时，InnoDB 会为它创建一个 Read View，记录当时哪些读写事务还没有提交等信息。假设这时事务 80 还在执行，事务 81 已经提交了。如果只比较事务 ID 的大小，就解释不了为什么 A 能读到 81 的修改，却不能读到 80 的修改。

这种通过 Read View 读取可见版本的方式称为**一致性读（Consistent Read）**，也叫快照读。InnoDB 按以下规则[判断版本的可见性](https://github.com/mysql/mysql-server/blob/8.4/storage/innobase/include/read0types.h#L150-L169)。

- 自己在这个事务中所做的修改，可以读到。
- 其他事务在创建 Read View 之前已经提交的修改，可以读到。
- 其他事务在创建 Read View 时尚未提交，或在创建之后才开始，它们所做的修改都读不到。

因此，第 4 步中 A 读到事务 80 写入的记录时，发现这个版本对自己不可见，就根据 Undo Log 还原出上一个版本，读到了事务 60 写入的 0。如果这笔支付单是事务 80 新插入的，往前找不到更早的版本，这次查询就不会返回这条记录。

到了第 6 步，虽然事务 80 已经提交了，但在可重复读隔离级别下，A 仍然沿用第 4 步创建的 Read View，所以查到的仍然是 0。

分别改变第一次读取的时间和事务隔离级别，可以观察到两种不同的结果。

- 去掉第 4 步。虽然 A 比 B 先执行了 `BEGIN`，但直到第 6 步才做第一次一致性读，这时 B 已经提交了，A 读到的就是 1。
- 在 A 执行 `BEGIN` 前先执行 `SET TRANSACTION ISOLATION LEVEL READ COMMITTED;`，将下一个事务的隔离级别改为读已提交（Read Committed，RC）。每次[一致性读](https://dev.mysql.com/doc/refman/8.4/en/innodb-consistent-read.html)都会取得新的快照，第 4 步读到 0，第 6 步读到 1。

### 二级索引的可见性判断

假设支付单表还有一个 `(user_id, status, create_time)` 索引。在可重复读实验中，将第 6 步改为查询用户 7 待支付的记录。

```sql
SELECT id, create_time FROM payment_order
WHERE user_id = 7 AND status = 0;
```

按照第 4 步创建的快照，A 仍然应该查到 20 号支付单。B 修改状态时，已经给旧的二级索引记录打上了删除标记，插入了一条新的索引记录。二级索引的记录中没有 `DB_TRX_ID` 和 `DB_ROLL_PTR`，无法直接通过事务 ID 判断可见性。

遇到打了删除标记的二级索引记录，或者相应的页被较新的事务修改过时，InnoDB 可能还需要[回到聚簇索引](https://dev.mysql.com/doc/refman/8.4/en/innodb-multi-versioning.html)检查记录的事务 ID，必要时根据 Undo Log 还原出旧版本。即使查询的字段在二级索引中都有，这次回表也可能省不掉。

### Undo Log 的清理

撤销插入操作所需的 Insert Undo Log 在事务提交后就可以丢弃。Update Undo Log 还用于还原旧版本，要等到所有快照都不再需要相应的旧版本后才能清理。InnoDB 在后台清理历史记录的过程称为 Purge。

假设对账事务从上午 9 点一直使用同一个快照到中午。即使它没有更新过一条记录，其他事务在这几个小时里修改的记录也可能需要保留旧版本，导致 Undo 表空间不断增大。

## 锁模型

普通的 `SELECT` 在可重复读隔离级别下可以读取记录的历史版本。如果需要读取最新的记录，并且在当前事务结束前阻止其他事务修改它，可以使用 `SELECT ... FOR UPDATE`。

### 记录锁

将 20 号支付单恢复为待支付并提交。按可重复读实验中的顺序执行 SQL，将第 4 步改为锁定读。

```sql
SELECT status FROM payment_order WHERE id = 20 FOR UPDATE;
```

B 执行 `UPDATE` 时，已经在主键为 20 的这条索引记录上加了一把**排他锁（Exclusive Lock，X 锁）**。`SELECT ... FOR UPDATE` 同样需要取得这条记录上的排他锁。在 B 中执行第 5 步的 `COMMIT`，等 B 释放了锁，A 才能继续执行，读到的状态是 1。如果 B 回滚，A 读到的就是 0。

这种读取最新记录并加锁的方式称为[锁定读](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html)（Locking Read），我们也经常称之为当前读。还有一种写法是 `SELECT ... FOR SHARE`，给读到的记录加**共享锁（Shared Lock，S 锁）**。多个事务可以同时持有同一条记录的共享锁，但这时其他事务要修改这条记录就需要等待。

InnoDB 的[记录锁](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking.html)（Record Lock）加在索引记录上。在给记录加锁之前，InnoDB 还会在表上加相应的意向锁（Intention Lock）。比如要给 20 号支付单加排他锁，就先在表上加意向排他锁（IX）。这样，另一个事务申请整张表的写锁时，检查表上的意向锁就能知道存在冲突，不必逐行去查。

### 间隙锁与 Next-Key Lock

结束两个连接中的事务，表中只保留主键为 10 和 20 的两条记录。在可重复读隔离级别下，A 先执行一次范围查询。

```sql
BEGIN;
SELECT id FROM payment_order WHERE id BETWEEN 10 AND 20;
```

然后在 B 中插入一条主键为 15 的记录。

```sql
BEGIN;
INSERT INTO payment_order (id, user_id, amount, status, create_time)
VALUES (15, 8, 50.00, 0, '2025-07-01 09:30:00');
```

B 可以正常插入。我们在 B 中执行 `ROLLBACK` 撤销这次插入，再在 A 中给原来的查询加上 `FOR UPDATE`。

```sql
SELECT id FROM payment_order WHERE id BETWEEN 10 AND 20 FOR UPDATE;
```

这时在 B 中重新执行同样的 `BEGIN` 和 `INSERT`，`INSERT` 会等待 A 释放锁。

如果我们只锁住 10 和 20，其他事务仍然可以在它们中间插入一条记录。这样 A 再执行一次相同的锁定读时，就会多读到一行，这种现象称为**幻读（Phantom Read）**。

为此，InnoDB 还可以锁住索引记录之间的间隙，这种锁称为**间隙锁（Gap Lock）**。将一条索引记录和它前面的间隙一起锁住，就称为 **Next-Key Lock**。比如 20 这条记录上的 Next-Key Lock 锁定的就是 `(10, 20]`。B 插入 15 时，需要在这个间隙中申请插入意向锁（Insert Intention Lock），因此被阻塞了。

在 B 等待期间，我们可以在 A 中通过 [`sys.innodb_lock_waits`](https://dev.mysql.com/doc/refman/8.4/en/sys-innodb-lock-waits.html) 查看哪个连接在等待、被哪个连接阻塞，以及涉及哪个索引。

```sql
SELECT waiting_pid, blocking_pid, locked_table, locked_index
FROM sys.innodb_lock_waits;
```

在 A 中执行 `COMMIT` 释放锁，B 就可以继续插入了。实验结束后在 B 中执行 `ROLLBACK` 即可。

在可重复读隔离级别下，普通的 `SELECT` 依靠同一个快照重复读取，其他事务可以插入新记录。范围锁定读则可以通过锁住间隙来阻止插入。换成读已提交隔离级别，InnoDB 一般不对搜索范围加间隙锁，检查外键约束、重复键等情况除外。

### 索引与加锁范围

用 `WHERE id = 20` 精确匹配已有的主键时，只需锁住这一条索引记录。改用支付单号更新状态时，加锁范围取决于查询能否利用索引。给实验表增加 `payment_no` 字段，先不建索引。

```sql
ALTER TABLE payment_order ADD COLUMN payment_no VARCHAR(32);
UPDATE payment_order SET payment_no = 'P0' WHERE id = 10;
UPDATE payment_order SET payment_no = 'P2' WHERE id = 20;
COMMIT;

EXPLAIN UPDATE payment_order SET status = 1 WHERE payment_no = 'P2';
```

没有可用的索引时，InnoDB 需要扫描聚簇索引才能找到 P2。在可重复读隔离级别下，这条 `UPDATE` 可能将[扫描到的索引记录和间隙](https://dev.mysql.com/doc/refman/8.4/en/innodb-locks-set.html)都锁住，其他用户创建支付单也得等着。给 `payment_no` 建立唯一索引，对比两次执行计划中的 `key` 和 `rows`。

```sql
CREATE UNIQUE INDEX uk_payment_no ON payment_order (payment_no);
EXPLAIN UPDATE payment_order SET status = 1 WHERE payment_no = 'P2';
```

使用这个唯一索引时，就可以直接找到 P2 对应的索引记录，再根据主键找到并锁住聚簇索引中的记录。

因此，排查锁等待时，除了看事务什么时候开始、什么时候提交，还要看 SQL 是通过哪个索引、扫描了多少条记录才找到要修改的那一行。
