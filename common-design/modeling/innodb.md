# InnoDB 工作原理

InnoDB 是 MySQL [默认的存储引擎](https://dev.mysql.com/doc/refman/8.4/en/storage-engines.html)。MySQL Server 负责 SQL 的解析和优化，InnoDB 负责数据的读写、索引的维护和事务处理。

下面以一张支付单表为例，看看 InnoDB 如何存储和查找数据，又如何保证事务的正确性。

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

## 数据的存储

MySQL 的数据都存放在数据目录下，每个数据库对应一个子目录。默认配置下，每张 InnoDB 表都有一个[独立表空间](https://dev.mysql.com/doc/refman/8.4/en/innodb-file-per-table-tablespaces.html)，对应子目录中的一个 `.ibd` 文件，表中的数据和索引都存放在这个文件中。

在文件内部，InnoDB 按照[段、区、页、行](https://dev.mysql.com/doc/refman/8.4/en/innodb-file-space.html)的层级来组织数据。

- **段**（Segment）：每个索引有两个段，分别管理 B+ 树的叶子节点和非叶子节点。`payment_order` 有两个索引，也就有四个段。
- **区**（Extent）：由连续的页组成，默认大小为 1MB，即 64 个页。段较小时逐页分配空间，用完 32 个页后就按区分配。这样相邻的数据在磁盘上会尽量放在一起，便于顺序读取。
- **页**（Page）：InnoDB 读写磁盘的基本单位，默认为 16KB。即使只读取一条 100 字节的记录，也会将它所在的整个页读入内存。接下来再访问这个页中的其他记录，就不需要读磁盘了。
- **行**（Row）：也就是一条记录，除了我们定义的字段，还有记录头和事务 ID 等隐藏信息。如果一行太长，InnoDB 会将较长的变长字段存放到单独的**溢出页**中，原来的位置只保留一个指针。

![InnoDB 的存储层级：表空间由段组成，段由区组成，区由 64 个连续的页组成，页中存放多行记录](./images/innodb-storage.svg)

### 页内的查找

一个页中可能有几百条记录，它们按主键顺序串成一个单向链表。插入记录时只需要修改前后的指针，不必挪动其他记录。

不过链表只能从头遍历，效率比较低。为此，InnoDB 将记录分成若干组，把每组最后一条记录的位置存放在**页目录**（Page Directory）中。查找时先在页目录中做二分查找，确定所在的组，再在组内顺序查找。

## 聚簇索引与二级索引

### B+ 树

页目录解决了页内的查找，要定位记录在哪个页，还需要给页也建立目录。目录项中记录了键值和对应的页号，目录本身也存放在页中。一个页放不下时就用多个页，再给它们建一层目录，最终组成一棵 **B+ 树**。

![从第 4 页出发，按照主键范围找到第 15 页，再在页中找到主键为 20 的记录](./images/innodb-btree.svg)

比如查找主键为 20 的记录，20 落在 `[10, 25)` 这个区间，沿着目录项找到第 15 页，再通过页目录找到这条记录。

最下面存放记录的页称为叶子节点，它们之间通过双向链表连接。因此做范围查询时，找到起始位置后，沿着链表依次往后读就可以了。

B+ 树的特点是层数很少。假设每个非叶子节点有 800 个目录项，每个叶子节点存放 32 条记录，三层就可以存放 `800 × 800 × 32 = 2048 万` 条记录。而上面两层合计只有 801 个页，约 12.5MB，很容易全部缓存在内存中，这时按主键查找一条记录，最多只需要读一次磁盘。

可见，单表能存放多少数据并没有固定的上限，它和记录的长度、内存的大小都有关系。

### 聚簇索引

按照主键组织、叶子节点中存放完整记录的索引，称为**聚簇索引**（Clustered Index）。也就是说，InnoDB 的表本身就是一棵 B+ 树。如果没有指定主键，InnoDB 会选用第一个所有列都非空的唯一索引，仍然没有的话，就生成一个[隐藏的行 ID](https://dev.mysql.com/doc/refman/8.4/en/innodb-index-types.html)。

主键的选择会影响写入的性能。使用自增主键时，新记录通常会追加到最右边的页。而使用随机的 UUID 时，插入的位置分散在各处，需要将更多的页读入内存。如果要插入的页已经满了，还要分配新的页，并移动一部分记录，这就是**页分裂**（Page Split）。

### 二级索引与回表

聚簇索引以外的索引称为**二级索引**（Secondary Index），每个二级索引也是一棵 B+ 树，叶子节点中存放的是索引字段和主键。比如 `idx_user_time` 中的记录按如下顺序排列。

| user_id | create_time | id |
| --- | --- | --- |
| 7 | 09:00:00 | 10 |
| 7 | 10:00:00 | 20 |
| 7 | 10:00:00 | 30 |
| 8 | 09:30:00 | 15 |

查询用户 7 最近的两笔支付单：

```sql
SELECT id, create_time, amount
FROM payment_order
WHERE user_id = 7
ORDER BY create_time DESC, id DESC
LIMIT 2;
```

通过 `idx_user_time` 可以直接找到主键 30 和 20，但索引中没有金额，还需要拿着主键到聚簇索引中去查，这个过程称为**回表**。如果去掉 `amount`，查询所需的字段在二级索引中就都有了，通常不需要回表，这就是**覆盖索引**（Covering Index）。

由于每个二级索引都会保存一份主键，主键越长，所有二级索引占用的空间也就越大。假设一张 1000 万行的表有 5 个二级索引，将 8 字节的 `BIGINT` 主键换成 16 字节的 UUID，仅主键部分就要多占用约 400MB。

## Buffer Pool

InnoDB 在内存中开辟了一块区域来缓存数据页和索引页，称为[缓冲池（Buffer Pool）](https://dev.mysql.com/doc/refman/8.4/en/innodb-buffer-pool.html)。读取数据时先在 Buffer Pool 中查找，没有再从磁盘读取。修改数据时，也是先修改内存中的页。已经修改、尚未写回磁盘的页称为**脏页**（Dirty Page），由后台线程陆续写回。

Buffer Pool 空间不足时需要淘汰旧的页，常用的做法是 [LRU](../../distributed-system-engineering/cache.md)，淘汰最长时间没有访问过的数据。但如果直接使用 LRU，月底对账时扫描一张 20GB 的表，就可能把平时经常访问的页全部挤出内存。

为此，InnoDB 将 LRU 链表分为新区和旧区，旧区默认约占 3/8，新读入的页先放到旧区。[默认配置下](https://dev.mysql.com/doc/refman/8.4/en/innodb-performance-midpoint_insertion.html)，只有在首次访问 1 秒之后再次被访问，才会移到新区。全表扫描读入的页通常只在短时间内被访问，因此会很快从旧区淘汰，不会影响新区中的热点数据。

## Redo Log 与 Undo Log

修改先发生在内存中，就要面对两个问题：事务提交后，脏页还没写回磁盘就宕机了怎么办？事务执行到一半，需要撤销怎么办？InnoDB 分别使用 Redo Log 和 Undo Log 来解决。

### Redo Log

[Redo Log](https://dev.mysql.com/doc/refman/8.4/en/innodb-redo-log.html) 记录了对页所做的修改。事务提交时，只需要将日志写入磁盘，不必立即写回数据页。

这样做主要是为了性能。如果 100 个事务各自修改同一页中的一条记录，每次提交都写回整个页，就要写 100 次 16KB 的数据。而日志只记录修改的内容，并且是顺序写入，多个事务还可以合并在一起刷盘。

这里的关键是，**脏页写回磁盘之前，相应的 Redo Log 必须先写入磁盘**，这就是**预写日志**（Write-Ahead Logging，WAL）。

随着脏页陆续写回，InnoDB 会向前推进**检查点**（Checkpoint）。检查点之前的修改已经反映到了数据页中，恢复时只需要处理之后的日志，旧日志占用的空间也可以重复使用。

### Undo Log

[Undo Log](https://dev.mysql.com/doc/refman/8.4/en/innodb-undo-logs.html) 记录了撤销修改所需的信息。比如将支付状态从 0 改为 1，就需要记录原来的值 0，回滚时再改回去。除了回滚，Undo Log 还用来还原记录的旧版本，后面介绍 MVCC 时会用到。

### 崩溃恢复

宕机重启后，InnoDB 需要处理两种情况。

- **事务已经提交，但脏页没有写回**：根据 Redo Log 补上缺少的修改。
- **事务没有提交，但脏页已经写回**：根据 Undo Log 撤销修改。

简单来说，Redo Log 保证已提交的修改不丢失，Undo Log 保证未提交的修改可以撤销，分别对应事务的持久性和原子性。

## Binlog 与两阶段提交

Redo Log 属于 InnoDB，而 Binlog 属于 MySQL Server，主要用于[主从复制](../../distributed-system-theory/replication.md)和数据恢复。一个事务要同时写入这两份日志，就需要保证它们的结果一致。

假设 InnoDB 先提交，Binlog 还没写就宕机了，主库上是支付成功，从库却收不到这次修改。反过来，如果先写完 Binlog，InnoDB 却回滚了，从库就会多出一笔支付成功的记录。

MySQL 通过**两阶段提交**（Two-Phase Commit，2PC）来解决这个问题。

1. **准备**（Prepare）：InnoDB 记录恢复事务所需的信息，此时事务既可以提交，也可以回滚。
2. **提交**（Commit）：MySQL Server 写入 Binlog，成功后通知 InnoDB 提交事务。

如果宕机时事务处于 Prepare 状态，重启后就看 Binlog 中有没有这笔完整的事务，[有则提交，没有则回滚](https://dev.mysql.com/doc/refman/8.4/en/binary-log.html)。

要保证宕机时不丢数据，[`innodb_flush_log_at_trx_commit`](https://dev.mysql.com/doc/refman/8.4/en/innodb-parameters.html#sysvar_innodb_flush_log_at_trx_commit) 和 [`sync_binlog`](https://dev.mysql.com/doc/refman/8.4/en/replication-options-binary-log.html#sysvar_sync_binlog) 都要设置为 1，即每次提交都将两份日志刷到磁盘，这也是 MySQL 8.4 的默认值。

另外，客户端执行 `COMMIT` 时如果连接断开，并不能确定事务是否已经提交，需要重新查询，或者通过幂等设计来保证重试的安全。

## MVCC 与一致读

假设事务 B 正在修改 20 号支付单，还没有提交，这时事务 A 要读取它。如果让 A 一直等到 B 提交，并发性能就会很差。InnoDB 的做法是保留记录的多个版本，让 A 读取旧版本，这就是**多版本并发控制**（Multi-Version Concurrency Control，MVCC）。

### 记录的版本

聚簇索引的每条记录中都有两个[隐藏字段](https://dev.mysql.com/doc/refman/8.4/en/innodb-multi-versioning.html)，分别保存最后一次修改它的事务 ID，以及指向 Undo Log 的回滚指针。沿着回滚指针，就可以依次还原出之前的版本。

![事务 80 修改了支付状态，连接 A 根据回滚指针找到 Undo Log，重建事务 60 写入的待支付版本](./images/innodb-version.svg)

### Read View

有了多个版本，还需要判断应该读取哪一个。执行普通的 `SELECT` 时，InnoDB 会创建一个**读视图**（Read View），记录当时有哪些事务还没有提交，并按以下规则判断。

- 自己所做的修改，可以读到。
- 创建 Read View 之前已经提交的修改，可以读到。
- 创建 Read View 时尚未提交，或者之后才开始的事务，它们的修改读不到。

如果当前版本不可见，就根据 Undo Log 继续往前找，直到找到可见的版本。这种读取方式称为[一致性读](https://dev.mysql.com/doc/refman/8.4/en/innodb-consistent-read.html)（Consistent Read），也叫快照读，它不需要加锁。

下面来看一个例子，20 号支付单原来的状态为 0。

| 顺序 | 事务 A | 事务 B |
| --- | --- | --- |
| 1 | `BEGIN;` | `BEGIN;` |
| 2 | | 将 `status` 改为 1 |
| 3 | 第一次查询 `status`，读到 0 | |
| 4 | | `COMMIT;` |
| 5 | 第二次查询 `status` | |

第 3 步中 B 还没有提交，它的修改对 A 不可见，所以 A 读到的是旧版本 0。第 5 步读到什么，取决于隔离级别，不同的隔离级别创建 Read View 的时机不同。

| 隔离级别 | 创建 Read View 的时机 | 第 5 步的结果 |
| --- | --- | --- |
| 读已提交（RC） | 每次一致性读都重新创建 | 读到 1 |
| 可重复读（RR，默认） | 事务中第一次一致性读时创建，之后一直沿用 | 仍然读到 0 |

需要注意的是，二级索引的记录中没有事务 ID，有时无法直接判断是否可见，还要回到聚簇索引中检查。因此即使用到了覆盖索引，也不一定能完全避免回表。

### 避免长事务

只要还有事务可能用到某个旧版本，对应的 Undo Log 就不能清理。InnoDB 在后台清理旧版本的过程称为 **Purge**。假设一个对账事务从上午 9 点运行到中午，即使它只做查询，这期间其他事务产生的旧版本也可能需要保留，导致 Undo 表空间不断增大。因此要尽量避免长事务，将大的任务拆分成多个小事务。

## 锁模型

MVCC 解决了读写之间的冲突，但两个事务要修改同一条记录时，仍然需要加锁。

### 记录锁

`UPDATE` 和 `SELECT ... FOR UPDATE` 会给记录加**排他锁**（X 锁），`SELECT ... FOR SHARE` 则加**共享锁**（S 锁）。多个事务可以同时持有共享锁，而排他锁和其他锁都不兼容，后来的事务需要等待。锁会一直持有到事务结束。

这种读取最新数据并加锁的方式称为[锁定读](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html)（Locking Read），也叫当前读。比如扣减余额之前要先检查余额是否充足，如果使用普通的 `SELECT`，读到的可能是旧版本，这时就应该使用 `SELECT ... FOR UPDATE`。

除了行锁，InnoDB 还会自动在表上加**意向锁**（Intention Lock），表示事务要锁定其中的某些行。这样其他事务要锁整张表时，检查意向锁就能知道是否存在冲突，不必逐行去查。

### 间隙锁与 Next-Key Lock

假设表中只有主键为 10 和 20 的两条记录，事务 A 执行范围查询：

```sql
SELECT id FROM payment_order WHERE id BETWEEN 10 AND 20 FOR UPDATE;
```

如果只锁住这两条记录，其他事务仍然可以插入 15，A 再次查询时就会多出一行，这种现象称为**幻读**（Phantom Read）。

因此，在可重复读隔离级别下，InnoDB 还会锁住记录之间的间隙，称为**间隙锁**（Gap Lock）。一条记录和它前面的间隙合在一起，称为 **Next-Key Lock**，比如 20 这条记录对应的范围就是 `(10, 20]`，这时插入 15 就需要等待。读已提交隔离级别下，一般不会使用间隙锁。

### 索引与加锁范围

InnoDB 的锁是[加在索引记录上](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking.html)的，因此加锁的范围取决于 SQL 使用了哪个索引。

假设表中还有一个支付单号字段 `payment_no`，通过它来更新状态：

```sql
UPDATE payment_order SET status = 1 WHERE payment_no = 'P2';
```

- **有唯一索引**：直接定位到这条记录，只锁住它自己。
- **没有索引**：需要扫描整个聚簇索引，在可重复读隔离级别下，会将[扫描到的记录和间隙](https://dev.mysql.com/doc/refman/8.4/en/innodb-locks-set.html)都锁住，其他用户连创建支付单都要等待。

因此，排查锁等待时，除了查看是哪个事务长时间没有提交，还要通过 `EXPLAIN` 确认 SQL 使用了哪个索引、扫描了多少条记录。通过 [`sys.innodb_lock_waits`](https://dev.mysql.com/doc/refman/8.4/en/sys-innodb-lock-waits.html) 可以查看当前的锁等待，以及阻塞它的连接。
