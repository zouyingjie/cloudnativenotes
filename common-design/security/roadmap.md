# 方案概览

大多数系统都是面向用户的，因此身份认证和权限管理是系统设计的重要组成部分。本篇我们对常见的认证和授权方案做个简要介绍。

## 身份认证

身份认证（Authentication）用来确认用户或服务的身份。我们常用的认证方式有以下几种。

- **用户名和密码**是我们平时使用最多的认证方式。用户注册时设置密码，后续登录时由服务端校验密码。
- **数字证书**常用于验证服务的身份。比如我们通过 HTTPS 访问网站时，浏览器需要验证网站的证书。服务之间还可以使用双向 TLS（mTLS）进行相互认证。
- **[WebAuthn](https://www.w3.org/TR/webauthn-3/)** 使用公私钥对进行认证。比如我们使用通行密钥（Passkey）登录网站时，设备在本地验证指纹或面容，网站使用注册时保存的公钥验证签名。

从[认证发生的位置](https://icyfenix.cn/architect-perspective/general-architecture/system-security/authentication.html)来看，TLS 在建立通信信道时进行认证，Basic、Digest 是 HTTP 协议提供的认证方式，而我们平时使用的表单登录则由应用程序完成认证。具体的认证过程我们在[身份认证](./auth.md)一篇中介绍。

### 密码的存储

用户注册时，服务端通常会为每个密码生成一个随机的盐值（Salt），使用 Argon2id 等[密码哈希算法](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)计算哈希值，将盐值、算法参数和哈希值一起保存。这样即使两个用户设置了相同的密码，由于盐值不同，得到的哈希值也不同。

用户登录时，服务端使用相同的盐值和参数重新计算哈希值，与保存的结果进行比较即可，整个过程无需保存明文密码。

### 多因素认证（MFA）

密码是用户知道的信息，硬件安全密钥是用户持有的物品，指纹是用户自身的特征，这些都可以用来验证用户的身份。

同时使用两类或以上的认证因素，称为[多因素认证](https://pages.nist.gov/800-63-4/sp800-63b.html)（Multi-Factor Authentication，MFA）。比如输入用户名和密码后，还需要输入手机验证器生成的一次性密码（OTP），就是我们常说的双因素认证（2FA）。

### 单点登录（SSO）

单点登录（Single Sign-On，SSO）解决的是用户在多个系统之间重复登录的问题。

比如企业内部的多个系统都接入了同一个身份提供方（Identity Provider，IdP）。用户第一次登录时，身份提供方会为用户建立会话。后续访问其他系统时，只要这个会话仍然有效，并且满足相应的认证要求，就不需要用户再次输入密码。

常见的单点登录方案有 Kerberos、CAS、SAML 和 [OpenID Connect（OIDC）](./permission.md#openid-connect) 等。

## 授权管理

确定了用户的身份后，还需要判断用户可以访问哪些资源、进行哪些操作，这就是授权（Authorization）。常用的[访问控制方式](./permission.md)有以下几种。

- **[ACL](./permission.md#acl)（Access Control List，访问控制列表）** 在资源上记录各个用户或用户组的访问权限，比如 Linux 文件系统的 ACL。
- **[RBAC](./permission.md#rbac)（Role-Based Access Control，基于角色的访问控制）** 将权限赋予角色，再将角色分配给用户或用户组。比如 Kubernetes 通过 Role 定义权限，通过 RoleBinding 将角色和用户关联起来。
- **[ABAC](./permission.md#abac)（Attribute-Based Access Control，基于属性的访问控制）** 根据用户、资源、操作以及环境等属性判断是否允许访问。

有时我们还需要授权第三方应用访问自己的数据。比如使用第三方应用同步网盘中的文件，可以通过 [OAuth 2.0](./permission.md#oauth-2-0) 授予它读取文件的权限。应用拿到访问令牌后，就可以在授权范围内访问网盘，无需我们将网盘的账号密码交给它。

## 凭据管理

HTTP 协议是无状态的。用户登录成功后，客户端在后续请求中需要携带相应的凭据，服务端才能识别出当前用户。

在 Web 应用中，通常由服务端创建会话（Session），保存用户 ID 等信息，并通过 [Cookie](https://www.rfc-editor.org/rfc/rfc6265.html) 将会话 ID 返回给浏览器。浏览器在后续符合条件的请求中会自动携带这个 Cookie，服务端根据会话 ID 查找对应的 Session。具体的交互过程可以参考 [Form 认证](./auth.md#form-认证)。

在分布式系统中，我们也经常使用带有数字签名的 [JWT](https://www.rfc-editor.org/rfc/rfc7519.html)（JSON Web Token）作为访问令牌。各个服务在本地[验证签名、签发方、接收方和有效期](https://www.rfc-editor.org/rfc/rfc9068.html#section-4)等信息后，就可以从令牌中获取用户身份和权限范围。

这里的 Session 用来保存会话状态，Cookie 是浏览器保存和发送数据的一种机制，JWT 则是一种令牌格式。实际使用中，Cookie 里也可以存放 JWT。

使用服务端会话时，删除 Session 就可以使对应的会话 ID 失效。如果各个服务只在本地校验 JWT，令牌在过期前通常仍然有效。要提前撤销令牌，还需要[记录并检查令牌的撤销状态](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html#jwt)。

## 云原生下的认证与授权

在微服务架构下，我们可以将认证和授权中与业务无关的部分交给 API 网关和服务网格（Service Mesh）来处理。

以 [Istio](https://istio.io/latest/docs/concepts/security/) 为例，我们可以在入口网关配置身份服务的公钥，用来验证 JWT 的签名，再通过访问策略限制客户端可以访问的接口。网关和后端服务之间可以通过 mTLS 验证彼此的身份。

![客户端从身份服务获取访问令牌，入口网关校验 JWT，服务网格通过 mTLS 验证服务身份，业务服务校验数据访问权限](./images/auth-overview.svg)

至于用户可以查看、修改哪些数据，通常还需要由业务服务根据具体的业务规则来判断。
