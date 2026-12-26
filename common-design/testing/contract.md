# 契约测试

在 [Web API 设计规范](../api/rest.md#兼容规范)一篇中，我们介绍了接口的兼容性问题。比如将响应中 `status` 字段的类型由整型改为字符串，服务端的功能测试可能都通过了，原来按整型解析这个字段的客户端却可能出错。

对于一个 HTTP 接口，通常会约定请求方法、路径、请求参数、响应状态码以及响应体的格式等。这些约定就是接口的**契约（Contract）**。通过契约测试（Contract Testing），可以分别验证接口的调用方和提供方是否遵守了双方的约定。

## 消费者驱动的契约测试

在实际开发中，经常使用 [OpenAPI](https://spec.openapis.org/oas/latest.html) 描述服务对外提供的接口，并根据这份描述校验请求和响应。如果同时修改了接口的实现和文档，两者仍然可以保持一致，但原有的调用方可能还在使用旧的接口。要判断这次修改会影响哪些调用方，还需要了解它们各自使用了哪些字段。

比如管理后台通过 `GET /users/1` 查询用户信息，用户服务返回的结果如下。

```json
{
  "id": "1",
  "name": "Alice",
  "status": 1
}
```

假设管理后台只使用了 `name` 和 `status` 两个字段，其中 `status` 为 `1` 表示账号已启用。可以在管理后台的测试中将这部分约定记录下来，交给用户服务去验证。这种方式称为**消费者驱动的契约测试（Consumer-Driven Contract Testing）**。这里管理后台是消费者（Consumer），用户服务是提供者（Provider）。

以 [Pact](https://docs.pact.io/getting_started/how_pact_works) 为例，双方可以分别在自己的项目中运行测试，无需同时启动管理后台和用户服务。

![消费者测试使用模拟服务生成契约，提供者验证时根据契约重放请求并核对实际响应](./images/consumer-contract.svg)

### 消费者测试

首先在管理后台的测试中约定，当用户 1 存在且账号已启用时，调用 `GET /users/1` 应该返回 `200 OK`，响应中包含字符串类型的 `name` 和值为 `1` 的 `status`。

测试时，使用管理后台已有的客户端代码向 Pact 启动的模拟服务发起请求。模拟服务检查请求是否符合约定，返回示例数据。然后检查客户端解析出的用户名是否为 Alice，账号状态是否为已启用。下面是使用 Pact JS 编写的示例。

```javascript
import test from 'node:test';
import assert from 'node:assert/strict';
import { PactV3, MatchersV3 } from '@pact-foundation/pact';

const { string, equal } = MatchersV3;

// 管理后台已有的客户端代码
async function getUser(baseUrl, id) {
  const res = await fetch(`${baseUrl}/users/${id}`);
  const body = await res.json();
  return { name: body.name, enabled: body.status === 1 };
}

const provider = new PactV3({ consumer: 'admin-console', provider: 'user-service' });

test('查询已启用的用户', () =>
  provider
    .given('用户 1 存在且已启用')
    .uponReceiving('查询用户 1')
    .withRequest({ method: 'GET', path: '/users/1' })
    .willRespondWith({
      status: 200,
      headers: { 'Content-Type': 'application/json' },
      body: { name: string('Alice'), status: equal(1) },
    })
    .executeTest(async (mockServer) => {
      const user = await getUser(mockServer.url, 1);
      assert.deepEqual(user, { name: 'Alice', enabled: true });
    }));
```

这里的 `string()` 表示只校验类型，`equal()` 表示值也必须相同。测试通过后，Pact 将请求、预期响应以及匹配规则等写入契约文件。

### 提供者验证

用户服务在测试环境中准备一个 ID 为 `1` 且已启用的账号。Pact 读取契约文件，向用户服务发起相同的请求，将实际返回的状态码和响应内容与契约中的约定进行比较。

这里的 `name` 使用[类型匹配](https://docs.pact.io/getting_started/matching)，用户名可以是 Alice，也可以是其他字符串。`status` 使用精确匹配，如果服务端把 `1` 改成了 `"1"` 或者 `0`，验证都会失败。比如改为字符串 `"1"` 时，Pact 给出的提示如下。

```text
$.status -> Expected '1' (String) to be equal to 1 (Integer)
```

如果管理后台还需要处理用户不存在的情况，可以为同一个请求增加一个测试用例。此时验证的[前置条件](https://docs.pact.io/getting_started/provider_states)是用户 1 不存在，预期的响应状态码为 `404 Not Found`。

## 接口的兼容性

假设我们希望使用字符串表示账号状态，可以先增加一个 `statusText` 字段，保留原来的 `status` 字段。在客户端能够忽略多余字段的情况下，用新旧两版管理后台生成的契约分别验证用户服务，结果如下。

| 用户服务返回的字段 | 旧版管理后台读取 `status` | 新版管理后台读取 `statusText` |
| --- | --- | --- |
| `"status": 1` | 通过 | 缺少 `statusText` |
| `"status": 1, "statusText": "active"` | 通过 | 通过 |
| `"statusText": "active"` | 缺少 `status` | 通过 |

可以看到，需要先发布同时返回两个字段的用户服务，再升级管理后台。等所有调用方都不再使用 `status` 字段后，才可以考虑删除它。

在持续集成中，可以通过 [Pact Broker](https://docs.pact.io/pact_broker/can_i_deploy) 保存不同版本的契约和验证结果。发布前，除了验证新版本之间的兼容性，还需要确认**即将发布的版本和线上正在运行的版本**能否一起工作。

契约测试只能验证双方写入契约的内容。比如上面约定了账号处于启用状态时接口返回 `"status": 1`。至于停用账号后系统能否拒绝该用户登录，还需要通过[功能测试](./function.md)来验证。
