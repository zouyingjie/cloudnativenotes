# 分布式会话

在介绍 [Form 认证](../common-design/security/auth.md#form-认证)时，我们提到用户登录成功后，服务端会创建一个会话（Session），并通过 Cookie 将会话 ID 返回给浏览器。后续请求中，服务端根据这个 ID 找到对应的 Session，就可以知道当前登录的是哪个用户。

如果应用只有一个实例，我们可以直接将 Session 保存在进程的内存中。在负载均衡器后面部署多个实例后，登录请求由实例 A 处理，下一次请求却可能被转发到实例 B。虽然浏览器携带了同一个 Cookie，B 在自己的内存中却找不到这条会话，用户就可能又被重定向到登录页面。

解决这个问题有两种思路，一种是让同一个用户的请求始终由同一个实例处理，另一种是让所有实例都能访问到同一份会话数据。下面我们分别来看这两种方式，再讨论会话的过期、注销以及多端登录的问题。

## 会话保持

一种简单的做法是让同一个用户的请求尽量落到同一个实例上，通常称为会话保持（Session Affinity），也叫粘性会话（Sticky Session）。

比如 [Kubernetes Service](https://kubernetes.io/zh-cn/docs/reference/networking/virtual-ips/#session-affinity) 可以将 `sessionAffinity` 设置为 `ClientIP`，在一定时间内将来自同一个客户端 IP 的连接转发到同一个后端 Pod。如果多个用户通过同一个代理访问服务，后端看到的源 IP 可能都一样，请求就容易集中到少数几个 Pod 上。

在 HTTP 层，负载均衡器也可以通过 Cookie 记录应该将请求转发给哪个实例。这个 Cookie 和前面保存会话 ID 的 Cookie 用途不同，前者供负载均衡器选择后端实例，后者供应用程序查找登录用户。

会话保持解决了请求路由的问题。如果实例重启，保存在进程内存中的 Session 也会丢失。应用发布、缩容时同样可能遇到这个问题。

## 会话共享

我们可以将 Session 保存到 Redis 或数据库中，各个实例根据会话 ID 到同一个地方查询。这样即使前后两次请求由不同的实例处理，也可以获取到同一份会话数据。

![登录请求由实例 A 处理，后续请求由实例 B 处理，两个实例使用同一个会话 ID 访问共享存储](./images/session.svg)

以 Java 为例，原来我们使用 Servlet 容器提供的 `HttpSession` 来保存用户信息。在 Spring Boot 项目中，可以使用 [Spring Session](https://docs.spring.io/spring-session/reference/guides/boot-redis.html) 将 Session 保存到 Redis 中，业务代码仍然通过 `HttpSession` 读写会话属性。

与本地会话相比，这种方式增加了访问共享存储的开销。实际使用中，我们通常只在 Session 中保存用户 ID、登录时间等少量信息。如果将完整的用户对象序列化后保存，一方面每次读写的数据量比较大，另一方面滚动升级时新旧版本的程序还需要能够读取对方写入的数据。

共享存储也可能出现故障。如果查询 Redis 超时，我们暂时无法确认用户的登录状态。对于需要登录才能访问的接口，可以提示用户稍后重试。如果直接将超时当作会话过期，用户即使重新登录，也可能因为同样的原因无法使用系统。

还有一种不太容易发现的情况是会话和普通缓存共用一个 Redis 实例。为了控制内存，缓存通常会配置 `allkeys-lru` 这样的[淘汰策略](./cache.md#过期与淘汰)。内存不足时，会话数据也可能被一起淘汰，从用户的角度看就是还没到过期时间却被退出了登录。缓存丢失后可以从数据库重新加载，会话丢失后用户只能重新登录，因此最好将会话保存在单独的实例中，并对内存使用量设置告警。

除了共享会话，也可以将用户 ID 等信息放在带有数字签名的 JWT 中，由客户端在每次请求时携带。各个实例在本地验证签名后就能知道当前用户是谁，不需要再访问共享存储，代价是令牌在过期之前很难主动撤销。两者的区别可以参考[凭据管理](../common-design/security/roadmap.md#凭据管理)，下面我们仍然以服务端会话为主。

## 会话的过期与注销

会话通常有两种[超时时间](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html#session-expiration)。

- **空闲超时（Idle Timeout）**。用户连续一段时间没有访问系统，会话失效。
- **绝对超时（Absolute Timeout）**。从登录开始计算，经过指定时间后，即使用户一直在访问系统，会话也会失效。

比如用户在 9:00 登录，空闲超时时间为 30 分钟，绝对超时时间为 8 小时。如果最后一次访问发生在 16:50，这次会话最迟也应该在 17:00 失效。使用 Redis 保存会话时，如果每次访问都将过期时间重新设置为 30 分钟，就需要额外检查会话的最晚失效时间。

用户退出登录时，服务端需要使对应的 Session 失效，同时通知浏览器删除 Cookie。只删除浏览器上的 Cookie，其他地方保存的会话 ID 仍然可能被继续使用。

多个实例共享会话后，注销操作还可能和正在处理的请求发生冲突。

1. 实例 A 根据会话 ID 读取了 Session，开始处理请求。
2. 用户在另一个页面退出登录，实例 B 删除了这个 Session。
3. 实例 A 处理完请求，将原来读取的 Session 连同新的过期时间一起写回 Redis。

如果第 3 步直接使用 `SET` 写入，已经删除的 Session 就又被创建出来了。对于只需要延长空闲时间的场景，我们可以直接对原来的 Key 执行 [`EXPIRE`](https://redis.io/docs/latest/commands/expire/)，Key 不存在时不会重新创建。需要修改会话内容时，则可以在存储端检查会话是否还存在、版本是否匹配，并将检查和更新作为一个原子操作执行。

## 多端登录

有些网站允许我们在账号设置中查看[当前登录的设备](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html#simultaneous-session-logons)。比如下班时忘了退出公司电脑上的账号，回家后还可以通过手机让这台电脑退出登录，手机上的会话仍然有效。

同一个用户分别在电脑和手机上登录，服务端会创建两个 Session。前面我们是根据会话 ID 查找用户，展示登录设备时则要反过来，根据用户 ID 查找这个用户的所有会话。

如果使用数据库保存会话，可以在会话表的 `user_id` 字段上建立索引。使用 Redis 时，也可以为每个用户维护一个集合，保存这个用户的会话 ID。比如 [Spring Session](https://docs.spring.io/spring-session/reference/api.html) 就提供了根据用户名查询会话的接口 `findByPrincipalName()`。

不过在 Spring Boot 中，默认使用的 `RedisSessionRepository` 只能根据会话 ID 查询，并没有维护用户到会话的索引。要使用上面的接口，需要将 `repository-type` 配置为 `indexed`，切换到 [`RedisIndexedSessionRepository`](https://docs.spring.io/spring-session/reference/configuration/redis.html#choosing-between-regular-and-indexed)。

会话过期后，集合中可能还保留着相应的 ID。展示列表时需要过滤掉已经失效的会话。用户选择退出某台设备时，服务端还需要确认这条会话属于当前用户，再将它删除。

## 分布式会话与单点登录

分布式会话通常解决的是同一个应用的多个实例如何共享登录状态。[单点登录](../common-design/security/roadmap.md#单点登录-sso)解决的是用户访问多个应用时重复登录的问题。

比如公司的办公系统和报销系统都接入了同一个身份提供方，用户可以只登录一次。两个系统分别创建自己的 Session，各自在多个实例之间共享。用户退出办公系统时，如果只删除了办公系统的 Session，报销系统和身份提供方的会话仍然可能有效。
