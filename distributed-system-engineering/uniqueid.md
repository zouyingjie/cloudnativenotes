# 分布式 ID

在设计数据库表时，我们经常会使用自增 ID 作为主键。如果将一张表拆分到多个数据库中，各个数据库独立生成的自增 ID 就可能重复。有时我们还需要在写入数据库之前就拿到 ID，比如给一次远程调用分配[请求 ID](../distributed-system-theory/overview.md#部分失效)，后续重试时继续使用这个 ID。

我们通常将这种在多个节点间生成唯一标识符的方式称为分布式 ID。除了唯一性，实际使用中还会考虑 ID 的长度、是否方便排序、生成时是否需要访问其他服务等。

## UUID

UUID（Universally Unique Identifier，通用唯一标识符）的一个好处是各个节点可以独立生成 ID。一个 UUID 占 128 位，通常使用 32 个十六进制字符和 4 个连字符表示，比如 `496a53aa-e690-4d8f-bf77-316d294e2f81`。

2024 年发布的 [RFC 9562](https://www.rfc-editor.org/rfc/rfc9562.html) 取代了 RFC 4122，在原有的基础上增加了 UUIDv6、UUIDv7 和 UUIDv8 三个版本。各个版本的生成方式有所不同。

| 版本 | 生成方式 |
| --- | --- |
| UUIDv1、UUIDv6 | 使用时间戳、时钟序列号和节点标识。v6 将时间戳的高位放在前面，方便按时间排序 |
| UUIDv2 | 用于 DCE Security，日常开发中比较少见 |
| UUIDv3、UUIDv5 | 分别使用 MD5 和 SHA-1 根据命名空间和名称计算，相同的输入可以生成相同的 ID |
| UUIDv4 | 除了版本和变体占用的 6 位，其余 122 位由随机数或伪随机数生成 |
| UUIDv7 | 前 48 位是 Unix 毫秒时间戳，其余部分除了版本和变体，还可以使用随机数、计数器等 |
| UUIDv8 | 除了版本和变体，其余位由应用自行定义 |

以笔者熟悉的 Java 和 Go 为例，Java 中的 [`UUID.randomUUID()`](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/UUID.html#randomUUID()) 生成的是 UUIDv4。

```java
import java.util.UUID;

public class UUIDDemo {
    public static void main(String[] args) {
        UUID id = UUID.randomUUID();
        System.out.println(id);
    }
}
```

Go 中可以使用 Google 提供的 [uuid](https://pkg.go.dev/github.com/google/uuid) 包生成 UUIDv4 和 UUIDv7。

```go
package main

import (
    "fmt"
    "log"

    "github.com/google/uuid"
)

func main() {
    fmt.Println("UUIDv4:", uuid.New())
    id, err := uuid.NewV7()
    if err != nil {
        log.Fatal(err)
    }
    fmt.Println("UUIDv7:", id)
}
```

下面是一组输出结果。

```text
UUIDv4: 496a53aa-e690-4d8f-bf77-316d294e2f81
UUIDv7: 01989e87-e56c-729b-a341-5faa691e4b24
```

UUIDv4 依赖随机数来保证唯一性，生成重复 ID 的概率很低。作为数据库主键使用时，仍然可以通过主键约束检查重复。

在介绍 [InnoDB 聚簇索引](../common-design/modeling/innodb.md#聚簇索引与二级索引)时，我们提到数据是按照主键顺序组织的。使用 UUIDv4 时，新插入的记录可能分布在索引的各个位置。使用 UUIDv7 时，按原始字节顺序比较，生成时间相近的 ID 通常也比较接近，写入会相对集中。

不过，同一毫秒内生成的 UUIDv7 未必按照生成顺序排列。不同机器之间还存在[时钟偏差](../distributed-system-theory/clock.md)，因此我们不能简单地通过两个 UUIDv7 的大小判断两次操作的先后顺序。

## 数据库自增 ID

在分库分表的情况下，我们也可以继续使用数据库的自增 ID。比如 MySQL 提供了两个[自增相关的参数](https://dev.mysql.com/doc/refman/8.4/en/replication-options-source.html#sysvar_auto_increment_increment)，`auto_increment_offset` 用来设置起始偏移量，`auto_increment_increment` 用来设置步长。

假设我们有三个数据库，步长都设置为 3，将偏移量分别设置为 1、2、3。对于三张新建的空表，各自生成的 ID 如下。

| 数据库 | 偏移量 | 自增 ID |
| --- | --- | --- |
| A | 1 | 1、4、7、10…… |
| B | 2 | 2、5、8、11…… |
| C | 3 | 3、6、9、12…… |

这种方式实现起来比较简单，麻烦的地方在于扩容。比如增加一个数据库后，如果直接从 4 开始分配 ID，就可能和数据库 A 已经分配的 ID 重复。调整步长时还需要考虑各个数据库已经使用的 ID 范围。

### 号段模式

美团在介绍 [Leaf](https://tech.meituan.com/2017/04/21/mt-leaf.html) 的文章中给出了另外一种做法。我们可以使用一张表记录某类业务已经分配出去的最大 ID，每次在数据库中申请一段连续的 ID。

比如数据库中记录的最大 ID 为 1000，实例 A 在事务中锁定这条记录，将最大 ID 修改为 2000。事务提交后，A 就可以在本地分配 1001～2000 的 ID。实例 B 再去申请时，拿到的就是 2001～3000。

这样每生成 1000 个 ID 只需要向数据库申请一次号段。实例 A 如果刚分配到 1100 就宕机了，剩下的 900 个 ID 可以直接丢弃。因此这种方式允许 ID 中间有空缺，实例 B 也可能先于 A 分配出更大的 ID。

如果等到第 1000 个 ID 分配完再去申请号段，接下来的一次请求就需要等待数据库返回结果。Leaf 的做法是在当前号段还没有用完时，提前在后台申请下一个号段。比如申请时数据库暂时无法访问，当前号段还剩 600 个 ID，按照每秒分配 200 个 ID 计算，还可以继续发号 3 秒钟。

## 雪花算法

Twitter 提出的 [Snowflake（雪花算法）](https://github.com/twitter-archive/snowflake/blob/snowflake-2010/src/main/scala/com/twitter/service/snowflake/IdWorker.scala) 将时间戳、机器 ID 和序列号组合成一个 64 位整数。下面是常用的一种划分方式。

![Snowflake 的 64 位结构，1 位符号位、41 位时间戳、10 位机器 ID 和 12 位序列号](./images/snowflake.svg)

- 最高位为符号位，始终为 0。
- 41 位时间戳记录从自定义起始时间到当前时间相差的毫秒数，大约可以使用 69 年。
- 10 位机器 ID 可以分配给 1024 个发号节点，也可以将其中 5 位分配给数据中心，另外 5 位分配给数据中心内的机器。
- 12 位序列号从 0 到 4095，同一个节点在一毫秒内可以生成 4096 个 ID。用完后可以等到下一毫秒再继续分配。

使用雪花算法时，需要保证同一时间不同的发号节点使用不同的机器 ID。比如在 Kubernetes 中滚动升级应用时，新旧 Pod 可能同时存在。如果把同一个机器 ID 分配给了两个 Pod，它们在同一毫秒内又使用了相同的序列号，就会生成重复的 ID。

另一个需要考虑的问题是时钟回拨。如果当前时间小于上一次生成 ID 的时间，可以暂停发号，等到时钟追上后再继续。进程重启后，内存中记录的上一次发号时间也会丢失，重新分配机器 ID 时同样需要考虑这个问题。

### ID 的精度问题

使用 Java 的 `long` 或 Go 的 `int64` 都可以保存雪花算法生成的 ID。不过在通过 Web API 将 ID 返回给浏览器时，还需要考虑 JavaScript 能够准确表示的整数范围。

比如服务端通过 JSON 返回两个相邻的 ID，我们在浏览器中解析这段 JSON。

```js
const ids = JSON.parse('[9007199254740992, 9007199254740993]')
console.log(ids[0] === ids[1]) // true
```

JavaScript 中 `Number` 能够表示的[最大安全整数](https://developer.mozilla.org/zh-CN/docs/Web/JavaScript/Reference/Global_Objects/Number/MAX_SAFE_INTEGER)为 `9007199254740991`。上面第二个 ID 在解析时就已经丢失了精度，再调用 `toString()` 也无法还原。因此我们通常在服务端将这类 ID 转成字符串，再返回给客户端。

## ID 与事务的提交顺序

UUIDv4 可以在本地直接生成，号段模式只在申请号段时需要访问数据库，雪花算法则需要管理机器 ID 和时钟。实际使用中，如果只是为了标识一条记录，上面几种方式都可以考虑。

有时我们还会根据 ID 增量同步数据。假设事务 A 和 B 先后拿到了自增 ID 101 和 102，但 B 先提交了。同步程序读到了 102，将它记录下来。等 A 提交后，下一次同步的查询条件已经变成了 `id > 102`，这样就漏掉了 101 这条记录。

可见，即使 ID 是递增的，事务也未必按这个顺序提交。我们可以从数据库日志中获取已经提交的修改，比如 PostgreSQL 就提供了[逻辑解码（Logical Decoding）](https://www.postgresql.org/docs/current/logicaldecoding-explanation.html)的功能。
