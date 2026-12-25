# 集成测试

在[单元测试](./unit-test.md)一篇中，我们验证了单次预留 GPU 时库存的变化。当时的库存保存在一个 Java 对象中，而实际项目中的库存通常保存在数据库里，由多个服务实例同时修改。SQL 写得是否正确、事务能否回滚、并发预留时会不会超卖，这些问题只有连接真实的数据库才能验证。

这种将程序和它依赖的数据库、消息队列或者其他模块放在一起，验证它们能否正确协作的测试，称为集成测试（Integration Testing）。

## 测试范围

集成测试比单元测试慢，准备数据也更麻烦，因此不需要把单元测试中的用例再执行一遍。以 GPU 库存为例，两者的分工大致如下。

| 验证的内容 | 测试方式 |
| --- | --- |
| 申请数量为 0、负数或者超过库存时的判断 | 单元测试 |
| SQL 语句、字段映射、唯一索引等约束 | 集成测试 |
| 创建失败时，已经预留的库存能否回滚 | 集成测试 |
| 多个请求并发预留时是否超卖 | 集成测试 |
| 消息能否正确地序列化、发送和消费 | 集成测试 |

测试时通常只启动与当前功能有关的依赖。验证库存预留只需要一个 MySQL，计费系统等其他服务仍然可以使用[测试替身](./unit-test.md#测试替身)。如果把所有服务都启动起来，就变成了端到端测试，出现问题时也更难定位。

## 测试环境

一种常见的做法是使用 H2 这类内存数据库来代替 MySQL，启动快，也不需要额外安装。但 H2 的 MySQL 兼容模式只兼容了部分语法，锁和事务隔离的实现也与 InnoDB 不同。在 H2 上通过的并发测试，并不能说明在 MySQL 上也没有问题。

另一种做法是连接一个公用的测试数据库。这样虽然使用了真实的 MySQL，但多个人同时执行测试时会相互影响，上一次测试残留的数据也可能导致下一次测试失败。

[Testcontainers](https://java.testcontainers.org/) 可以在测试开始时通过 Docker 启动一个 MySQL 容器，测试结束后自动删除。这样每次测试使用的都是全新的数据库，版本也可以和生产环境保持一致。使用时需要添加以下依赖。

```xml
<dependency>
    <groupId>org.testcontainers</groupId>
    <artifactId>testcontainers-junit-jupiter</artifactId>
    <version>2.0.5</version>
    <scope>test</scope>
</dependency>
<dependency>
    <groupId>org.testcontainers</groupId>
    <artifactId>testcontainers-mysql</artifactId>
    <version>2.0.5</version>
    <scope>test</scope>
</dependency>
```

> Testcontainers 2.x 调整了模块和包的名称，1.x 版本对应的模块为 `junit-jupiter` 和 `mysql`。

## 并发预留库存

首先创建两张表，分别保存各个规格的可用库存和 Pod 的创建记录。其中 `request_id` 由调用方生成，通过唯一索引避免同一个请求重复创建 Pod。

```sql
CREATE TABLE gpu_stock (
    spec_id   BIGINT PRIMARY KEY,
    available INT NOT NULL
);

CREATE TABLE gpu_pod (
    id         BIGINT AUTO_INCREMENT PRIMARY KEY,
    request_id VARCHAR(64) NOT NULL UNIQUE,
    spec_id    BIGINT NOT NULL,
    gpu_count  INT NOT NULL
);
```

接下来实现创建 Pod 的逻辑，在同一个事务中预留库存并保存记录。为了便于说明，这里直接使用 JDBC。

```java
import java.sql.Connection;
import java.sql.SQLException;
import javax.sql.DataSource;

class GpuPodRepository {
    private final DataSource dataSource;

    GpuPodRepository(DataSource dataSource) {
        this.dataSource = dataSource;
    }

    boolean create(String requestId, long specId, int count) throws SQLException {
        try (Connection conn = dataSource.getConnection()) {
            conn.setAutoCommit(false);
            try {
                boolean reserved = tryReserve(conn, specId, count);
                if (reserved) {
                    insertPod(conn, requestId, specId, count);
                }
                conn.commit();
                return reserved;
            } catch (SQLException e) {
                conn.rollback();
                throw e;
            }
        }
    }

    private boolean tryReserve(Connection conn, long specId, int count)
            throws SQLException {
        // 先查询库存，够用时再扣减
        try (var query = conn.prepareStatement(
                "SELECT available FROM gpu_stock WHERE spec_id = ?")) {
            query.setLong(1, specId);
            try (var rs = query.executeQuery()) {
                if (!rs.next() || rs.getInt(1) < count) {
                    return false;
                }
            }
        }
        try (var update = conn.prepareStatement(
                "UPDATE gpu_stock SET available = available - ? WHERE spec_id = ?")) {
            update.setInt(1, count);
            update.setLong(2, specId);
            return update.executeUpdate() == 1;
        }
    }

    private void insertPod(Connection conn, String requestId, long specId, int count)
            throws SQLException {
        try (var insert = conn.prepareStatement(
                "INSERT INTO gpu_pod (request_id, spec_id, gpu_count) VALUES (?, ?, ?)")) {
            insert.setString(1, requestId);
            insert.setLong(2, specId);
            insert.setInt(3, count);
            insert.executeUpdate();
        }
    }
}
```

然后编写测试。假设某个规格还剩 10 张卡，20 个请求同时到达，每个请求申请 1 张，预期刚好有 10 个请求成功，剩余库存为 0。

```java
import static org.junit.jupiter.api.Assertions.assertEquals;

import com.mysql.cj.jdbc.MysqlDataSource;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.mysql.MySQLContainer;

@Testcontainers
class GpuPodRepositoryTest {
    static final long SPEC_ID = 1;

    @Container
    static final MySQLContainer MYSQL =
        new MySQLContainer("mysql:8.4").withInitScript("schema.sql");

    static MysqlDataSource dataSource;
    static GpuPodRepository repository;

    @BeforeAll
    static void connect() {
        dataSource = new MysqlDataSource();
        dataSource.setUrl(MYSQL.getJdbcUrl());
        dataSource.setUser(MYSQL.getUsername());
        dataSource.setPassword(MYSQL.getPassword());
        repository = new GpuPodRepository(dataSource);
    }

    @BeforeEach
    void resetData() throws SQLException {
        execute("DELETE FROM gpu_pod");
        execute("DELETE FROM gpu_stock");
        execute("INSERT INTO gpu_stock VALUES (1, 10)");
    }

    @Test
    void doesNotOversellWhenRequestsAreConcurrent() throws Exception {
        int requests = 20;
        var barrier = new CyclicBarrier(requests);
        var results = new ArrayList<Future<Boolean>>();

        try (var executor = Executors.newFixedThreadPool(requests)) {
            for (int i = 0; i < requests; i++) {
                String requestId = "request-" + i;
                results.add(executor.submit(() -> {
                    barrier.await(); // 等所有线程就绪后同时开始
                    return repository.create(requestId, SPEC_ID, 1);
                }));
            }
        }

        int succeeded = 0;
        for (var result : results) {
            if (result.get()) {
                succeeded++;
            }
        }

        assertEquals(10, succeeded);
        assertEquals(0, queryInt("SELECT available FROM gpu_stock WHERE spec_id = 1"));
        assertEquals(10, queryInt("SELECT COUNT(*) FROM gpu_pod"));
    }

    private void execute(String sql) throws SQLException {
        try (var conn = dataSource.getConnection(); var stmt = conn.createStatement()) {
            stmt.execute(sql);
        }
    }

    private int queryInt(String sql) throws SQLException {
        try (var conn = dataSource.getConnection();
             var stmt = conn.createStatement();
             var rs = stmt.executeQuery(sql)) {
            rs.next();
            return rs.getInt(1);
        }
    }
}
```

在 MySQL 8.4 中使用默认的隔离级别执行上面的测试，结果如下。

```text
doesNotOversellWhenRequestsAreConcurrent() ✘ expected: <10> but was: <20>
```

20 个请求全部成功，此时查询数据库，库存已经变成了 -10。原因在于查询和扣减是两条语句，多个事务同时读到库存为 10，都认为库存够用，然后依次执行了扣减。虽然它们在同一个事务中，但普通的 `SELECT` 读取的是快照，不会阻止其他事务修改库存。

多执行几次会发现，成功的请求数并不固定，其中有一次是 14 个。这是因为每次运行时各个线程执行的先后顺序不同。代码中的 `CyclicBarrier` 用来让所有线程就绪后再同时开始，如果没有它，前面的请求可能在后面的请求开始之前就执行完了，问题也就不容易暴露出来。

要解决超卖，可以将判断和扣减放到同一条 `UPDATE` 语句中，再根据影响的行数判断是否预留成功。

```java
private boolean tryReserve(Connection conn, long specId, int count)
        throws SQLException {
    try (var update = conn.prepareStatement(
            "UPDATE gpu_stock SET available = available - ? "
                + "WHERE spec_id = ? AND available >= ?")) {
        update.setInt(1, count);
        update.setLong(2, specId);
        update.setInt(3, count);
        return update.executeUpdate() == 1;
    }
}
```

执行 `UPDATE` 时，InnoDB 会给这条库存记录加上[排他锁](../modeling/innodb.md)，其他事务需要等待当前事务提交，再根据最新的库存判断条件是否满足。修改后连续执行了 5 次，每次都刚好有 10 个请求成功，剩余库存为 0。

需要注意的是，并发测试可以发现问题，但不能证明没有问题。这里能够确定不会超卖，依据的是数据库对加锁和条件更新的保证，测试用来确认代码正确地使用了它，并防止以后的修改破坏这个逻辑。

## 事务回滚

预留库存之后，保存 Pod 记录也可能失败，此时已经扣减的库存应该恢复。比如同一个请求因为网络超时被重复提交，第二次写入时就会违反 `request_id` 的唯一索引。

```java
@Test
void rollsBackStockWhenPodCannotBeSaved() throws SQLException {
    assertTrue(repository.create("request-1", SPEC_ID, 2));

    assertThrows(SQLIntegrityConstraintViolationException.class,
        () -> repository.create("request-1", SPEC_ID, 2));

    assertEquals(8, queryInt("SELECT available FROM gpu_stock WHERE spec_id = 1"));
    assertEquals(1, queryInt("SELECT COUNT(*) FROM gpu_pod"));
}
```

第一次请求成功后，库存由 10 变为 8。第二次请求先扣减库存，然后在写入记录时失败，事务回滚，库存仍然为 8。如果把两个操作拆到了不同的事务中，库存就会变成 6，测试也就失败了。

在 Spring 项目中，事务通常通过 `@Transactional` 来管理。如果在测试方法上也加了这个注解，业务代码默认会[加入测试的事务](https://docs.spring.io/spring-framework/reference/testing/testcontext-framework/tx.html)，并在测试结束后回滚。这样清理数据比较方便，但业务代码的事务并没有真正提交。因此验证提交和回滚时，不适合在测试方法上添加该注解。

## 集成测试的维护

集成测试的数量增加后，需要在执行速度和用例之间的隔离上做一些取舍。

- **容器的复用**。上面的 `MYSQL` 是静态字段，同一个测试类中的用例共用一个容器。如果改为实例字段，每个用例都会启动一个新的容器，隔离得更彻底，但会慢很多。
- **数据的清理**。共用容器时，每个用例执行前都要重置数据。在开始前清理比在结束后清理更可靠，即使上一个用例中途失败，也不会影响当前用例。
- **版本的一致**。镜像应该指定明确的版本，并与生产环境保持一致，不要使用 `latest`。如果项目使用 Flyway 等工具管理表结构，测试时也应该执行同样的脚本，而不是单独维护一份。

在 [CI/CD 流水线](../../cloudnative/devops/cicd.md)中，可以先执行单元测试，通过后再执行集成测试，这样简单的问题可以更早发现。执行集成测试的构建节点需要能够访问 Docker。

集成测试验证的是单个服务和它的依赖。如果依赖的是其他团队维护的服务，接口可能在不知情的情况下发生变化，这类问题可以通过[契约测试](./contract.md)来发现。
