# 单元测试

开发新功能时，除了要验证新增的功能是否符合预期，还要确认这次修改有没有影响原有的功能。如果每次都需要把整个系统部署起来，再通过页面操作一遍，光是准备测试环境就要花费不少时间。

对于业务规则、计算逻辑以及状态的变更等，通常可以直接调用相应的代码，检查返回值或对象的状态。这类针对一小段程序逻辑、可以独立而且快速地执行的自动化测试，称为单元测试（Unit Testing）。

## 测试的范围和规模

单元测试中的单元可以是一个函数、一个类，也可以是相互协作的几个类。比如计算一笔费用时，可能需要根据资源的规格选择计费策略，再根据使用时长计算费用。即使这个过程涉及多个类，也可以把计费逻辑作为一个整体来测试。

[《Google 软件工程》](https://abseil.io/resources/swe-book/html/ch11.html)一书中对测试的范围和规模做了区分。

- **测试范围（Scope）** 指的是要验证的功能涉及哪部分代码。比如单独验证计费规则，验证计费程序能否正确读写数据库，以及从用户提交任务一直验证到生成账单，涉及的范围就有所不同。
- **测试规模（Size）** 指的是运行测试需要使用的资源。比如是否需要启动其他进程、是否需要访问网络，以及执行一次测试需要多长时间等。Google 据此将测试分为小型、中型和大型测试。

比如只想验证一条计费规则，却必须先启动整个 Spring 容器，再连接远程的计费系统，测试的范围虽然很小，运行一次的开销却不小。

实际开发中，通常会将计算和判断的逻辑从数据库操作、远程调用中独立出来。各种计费规则可以通过单元测试来验证，数据库的读写、事务的提交与回滚等通过[集成测试](./integration.md)来验证，再选取几个主要的业务流程做端到端测试。

![测试金字塔，单元测试验证计费规则，集成测试验证账单读写，端到端测试验证完整业务流程](./images/test-pyramid.svg)

按照这种方式组织测试，单元测试的数量最多，集成测试次之，端到端测试最少，也就形成了我们常说的[测试金字塔](https://martinfowler.com/bliki/TestPyramid.html)。至于每一层各占多大的比例，则需要根据项目的实际情况来确定。

## 单元测试的编写

以我参与过的 GPU 算力平台为例。用户创建 GPU Pod 时，平台需要根据用户选择的规格和申请的 GPU 数量检查库存，还需要校验租户的余额。对于同一个创建接口，库存不足、余额不足以及创建成功时需要验证的内容各不相同。

先把其中的库存预留逻辑简化一下。假设某个规格还剩 4 张 GPU 卡，用户申请 2 张时，可以预留 2 张，剩余 2 张。申请 4 张时，刚好可以全部预留。如果申请 5 张，预留失败，原来的 4 张卡仍然可用。

下面使用 JUnit 5 的[参数化测试](https://docs.junit.org/5.12.2/user-guide/#writing-tests-parameterized-tests)来验证这个规则。

```java
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

import static org.junit.jupiter.api.Assertions.assertEquals;

class GpuStockTest {
    @ParameterizedTest(name = "库存 {0} 张，申请 {1} 张，预期剩余 {3} 张")
    @CsvSource({
        // 库存, 申请数量, 预留成功, 剩余库存
        "4,  2, true,  2",
        "4,  4, true,  0",
        "4,  5, false, 4",
        "4,  0, false, 4",
        "4, -1, false, 4"
    })
    void reserveGpu(int available, int requested,
                    boolean success, int remaining) {
        GpuStock stock = new GpuStock(available);

        boolean reserved = stock.tryReserve(requested);

        assertEquals(success, reserved);
        assertEquals(remaining, stock.available());
    }
}
```

::: details GpuStock 的示例代码

```java
class GpuStock {
    private int available;

    GpuStock(int available) {
        this.available = available;
    }

    boolean tryReserve(int requested) {
        if (requested <= 0 || requested > available) {
            return false;
        }
        available -= requested;
        return true;
    }

    int available() {
        return available;
    }
}
```

:::

`@CsvSource` 中的每一行数据都会单独执行一次测试。除了前面提到的三种情况，还增加了申请数量为 0 和负数的情况。

可以看到，上面的测试方法分为三部分，这种写法通常称为 AAA（Arrange、Act、Assert）。

1. **准备数据（Arrange）**。创建一个指定了可用库存的 `GpuStock` 对象。
2. **执行操作（Act）**。调用 `tryReserve()` 预留库存。
3. **验证结果（Assert）**。检查预留是否成功，以及预留后还剩多少库存。

这里用了两个断言。假设库存不足时，程序返回了 `false`，却把剩余的库存扣掉了，只检查返回值就发现不了这个问题。**一个测试用例可以有多个断言，只要它们验证的是同一个行为。**

后续可以将检查库存的逻辑抽取成一个私有方法，或者根据库存总量和已预留的数量计算可用库存。只要对外提供的接口和行为没有发生变化，上面的测试就不需要修改。这也是 Google 在[单元测试](https://abseil.io/resources/swe-book/html/ch12.html)一章中建议按照程序对外提供的行为来组织测试用例的原因。

这里只验证了单次预留时库存的变化。多个请求并发预留时能否避免超卖，还要结合实际使用的存储和并发控制方式进行测试，具体可以参考[集成测试](./integration.md#并发预留库存)一篇。

## 测试替身

上面的例子直接创建了一个 `GpuStock` 对象。如果要测试创建 GPU Pod 的逻辑，还需要准备租户余额、库存等数据。假设余额需要调用计费系统的接口来查询，每次测试余额不足的情况，都要先到计费系统中修改余额就比较麻烦了。

这时可以使用[测试替身（Test Double）](https://abseil.io/resources/swe-book/html/ch13.html)来代替这些依赖。常用的有以下几种。

| 测试替身 | 用途 | 举例 |
| --- | --- | --- |
| Stub（桩） | 为指定的调用提供预先设置好的返回值 | 调用余额查询接口时，返回余额不足 |
| Fake | 提供一个简化的实现 | 使用内存中的 Map 实现 Pod 记录的保存和查询 |
| Mock | 验证被测程序与其他组件之间的交互 | 创建失败时，检查程序有没有发出创建成功的通知 |

对于计费策略、库存计算等可以直接在内存中运行的代码，通常使用原来的实现就可以了。对于需要远程调用的库存服务和余额服务，可以通过 Mockito 指定它们的返回值。下面只列出余额不足时的测试方法。

```java
@Test
void rejectsCreationWhenBalanceIsInsufficient() {
    var command = new CreateGpuPodCommand(TENANT_ID, SPEC_ID, IMAGE_ID);
    lenient().when(stockService.getAvailableStock(SPEC_ID))
        .thenReturn(stockWithAvailableCount(1));
    given(balanceService.hasEnoughBalance(TENANT_ID, SPEC_ID))
        .willReturn(false);

    assertThrows(BalanceInsufficientException.class,
        () -> gpuPodService.create(command));

    verify(eventPublisher, never()).publish(any(GpuPodCreated.class));
}
```

虽然这几个对象都可以通过 Mockito 的 `mock()` 方法来创建，但在这个测试中，库存服务和余额服务起的是 Stub 的作用，事件发布器起的是 Mock 的作用。

这个测试只关心余额不足时请求被拒绝，并且没有发布创建成功的事件。至于程序先检查库存还是先检查余额，查询了几次余额，通常都不需要在这里进行验证。否则只是调整一下检查顺序，原来的测试也可能会失败。

这也是库存服务使用 `lenient()` 的原因。使用 `MockitoExtension` 时，Mockito 默认会检查有没有多余的设置。如果程序先检查余额，发现不足后直接拒绝，库存的返回值就没有用到，测试会报 `UnnecessaryStubbingException` 错误。这种检查有助于清理无用的代码，因此只需要对确实可能用不到的设置使用 `lenient()`。

在创建成功的用例中，可以验证程序是否调用了 `publish()` 方法，检查提交的事件中是否包含了正确的 Pod ID。至于消息能否正确地序列化、发送到消息队列并被消费，还需要通过[集成测试](./integration.md)来验证。

## 代码覆盖率

持续集成过程中经常会统计代码覆盖率。行覆盖率用来统计测试执行过的代码行占可执行代码行的比例，分支覆盖率则用来统计各个判断分支的执行情况。

我们来做个简单的实验。将上面 `tryReserve()` 方法中的 `requested > available` 改为 `requested >= available`，这样申请数量刚好等于库存时，程序就会错误地拒绝这次申请。分别执行修改前后的库存预留测试，结果如下。

| 测试用例 | `requested > available` | `requested >= available` |
| --- | --- | --- |
| 保留全部 5 组数据 | 全部通过 | 申请 4 张卡的用例失败 |
| 去掉申请 4 张卡的用例 | 全部通过 | 全部通过 |

去掉这条用例后，申请 2 张卡时预留成功，申请 5 张卡时预留失败，两个分支仍然都能执行到，但测试已经发现不了这个错误了。

可以看到，[代码覆盖率](https://martinfowler.com/bliki/TestCoverage.html)可以帮助找出没有执行过的代码。至于有没有遗漏某个边界条件、执行的结果是否正确，还要看具体的测试用例和断言。

## 单元测试的维护

Vladimir Khorikov 在《[Unit Testing Principles, Practices, and Patterns](https://www.manning.com/books/unit-testing)》一书中提出，可以从四个方面来衡量一个单元测试的价值。

- **防止回归**。修改代码引入了缺陷时，测试能及时发现问题。比如上面申请数量刚好等于库存的用例。
- **抗重构能力**。调整程序的内部实现，原有的功能没有变化时，相应的测试仍然可以通过。
- **快速反馈**。开发人员在本地修改完代码后，可以很快知道这次修改有没有影响原有的功能。
- **易于维护**。通过测试用例就能看出被测试的业务规则，测试失败时也容易定位问题。

在实际开发中，计费规则、资源分配、状态流转等逻辑通常值得多花些时间来编写单元测试。对于简单的 getter、setter，或者直接转调其他组件的方法，逐个编写单元测试的收益就比较有限了。

测试代码和业务代码一样也需要维护。比如上面每组数据中都写了初始库存和预期的剩余库存。虽然有些重复，但看一行数据就能知道这条用例验证的内容。如果为了省去最后一列，在测试里也写一遍库存扣减的逻辑，两段代码就可能犯同样的错误。

测试用例之间还应该相互独立。比如上面的几个用例都使用 4 张卡作为初始库存。如果让它们共用一个库存对象，先执行的用例扣减了库存，后面的用例就可能出现单独执行时通过、一起执行时失败的情况。

对于和时间有关的逻辑，比如判断资源租约是否到期，可以将当前时间作为参数传入，分别验证到期前、到期时和到期后的处理逻辑。这样既不用等待租约到期，也不会因为测试运行得快慢而影响结果。

## 测试驱动开发

在上面的例子中，只要确定库存预留失败时的返回值、剩余库存是否发生变化，就可以先写出测试用例。至于 `GpuStock` 内部用什么方式记录库存，可以在实现时再考虑。

先写一个测试用例，运行并确认它因为缺少相应的功能而失败。接下来编写代码让这个测试通过，再对代码进行重构，确保已有的测试仍然可以通过。这样每次增加一点功能，重复上述过程，就是我们常说的[测试驱动开发](https://martinfowler.com/bliki/TestDrivenDevelopment.html)（Test-Driven Development，TDD）。

在维护一个缺少单元测试的项目时，也可以从每次修复的缺陷入手。先增加一个能够重现问题的测试用例，确认在原来的代码上执行失败，修复后再执行一次。以后修改这部分代码时，这个用例也就成了[回归测试](./function.md#回归测试)的一部分。
