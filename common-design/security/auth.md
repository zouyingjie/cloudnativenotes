# 身份认证

在[方案概览](./roadmap.md)中，我们介绍了身份认证和授权的关系。本篇我们先来看下网站如何验证用户的身份，以及服务之间如何验证彼此的身份。

## HTTP 协议认证

[RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#section-11) 定义了 HTTP 协议的认证框架。我们访问一个需要认证的资源时，如果没有提供凭据或者凭据无效，服务端可以返回 `401 Unauthorized`，通过 `WWW-Authenticate` 响应头告知客户端支持的认证方案。客户端选择相应的方案，将凭据放到 `Authorization` 请求头中，重新发起请求。

如果是代理服务器要求客户端进行认证，则返回 `407 Proxy Authentication Required`，对应的响应头和请求头分别为 `Proxy-Authenticate` 和 `Proxy-Authorization`。

以客户端通过代理服务器访问资源为例，两种认证流程如下：

![HTTP 源服务器认证（401）与代理服务器认证（407）流程](./images/http-auth.svg)

### Basic 认证

[RFC 7617](https://www.rfc-editor.org/rfc/rfc7617.html) 定义了 Basic 认证。假设我们访问的资源需要使用 Basic 认证，服务端返回的响应如下：

```http
HTTP/1.1 401 Unauthorized
WWW-Authenticate: Basic realm="Dev", charset="UTF-8"
```

其中，`realm` 用来标识受保护的区域。客户端将用户名和密码用冒号拼接起来，然后进行 Base64 编码。比如用户名为 `admin`，密码为 `12345`，对 `admin:12345` 进行 Base64 编码后得到 `YWRtaW46MTIzNDU=`，最终发送的请求头如下：

```http
Authorization: Basic YWRtaW46MTIzNDU=
```

可以看到，Basic 认证只对用户名和密码做了编码，拿到请求头就可以还原出用户名和密码，因此需要结合 HTTPS 使用。

### Digest 认证

[Digest（摘要认证）](https://www.rfc-editor.org/rfc/rfc7616.html) 同样使用用户名和密码进行认证。服务端在 `401` 响应中返回一个随机数（`nonce`），并指定计算摘要的算法。

```http
HTTP/1.1 401 Unauthorized
WWW-Authenticate: Digest realm="Dev", nonce="<nonce>", algorithm=SHA-256, qop="auth"
```

客户端根据用户名、密码、`nonce`、请求方法和请求路径等信息计算摘要，将结果放到 `Authorization` 请求头中重新发起请求。服务端按相同的规则计算摘要，再与客户端提交的结果进行比较。

这样就避免了在请求头中直接传递密码。不过摘要认证并没有加密请求内容，弱密码仍然可能被离线猜解，因此还需要使用 HTTPS。

### Bearer 认证

我们在调用 API 时，经常会在请求头中携带一个访问令牌（Access Token）。[RFC 6750](https://www.rfc-editor.org/rfc/rfc6750.html) 定义了在 OAuth 2.0 中使用 Bearer Token 访问受保护资源的方式，常见的请求格式如下：

```http
GET /profile HTTP/1.1
Host: api.example.com
Authorization: Bearer <token>
```

服务端校验访问令牌后，还需要检查令牌的权限范围（`scope`）是否允许访问相应的资源。令牌过期时，服务端返回 `401 Unauthorized`，令牌有效但权限不足时，则返回 `403 Forbidden`。

Bearer Token 的特点是持有者拿到令牌就可以在授权范围内访问资源，因此除了使用 HTTPS 传输外，还要避免将令牌写入 URL 和访问日志。

## Form 认证

虽然 HTTP 协议提供了基本的认证框架，但大多数网站都有自己的登录页面。我们通过 HTML 表单提交用户名和密码，由应用程序完成身份验证，这种方式也叫做表单认证（Form-based Authentication）。

<img src="./images/form-login.png" alt="GitHub 登录表单" width="472" />

以常见的 Session 和 Cookie 为例，浏览器和服务端的交互流程如下：

![表单登录、后续请求和退出登录时 Session 与 Cookie 的交互流程](./images/form-session.svg)

用户登录成功后，服务端创建一个会话（Session），保存当前用户的 ID 等信息，并通过 `Set-Cookie` 响应头将会话 ID 返回给浏览器。

```http
Set-Cookie: session_id=<session-id>; Path=/; Secure; HttpOnly; SameSite=Lax
```

后续访问该网站时，浏览器会在符合条件的请求中自动携带这个 Cookie。

```http
Cookie: session_id=<session-id>
```

服务端根据会话 ID 查找对应的 Session，就可以确定当前登录的用户。

用户退出登录时，服务端将 Session 作废，同时通过 `Set-Cookie` 将会话 Cookie 的 `Max-Age` 设置为 `0`，通知浏览器删除它。此后即使浏览器再次提交原来的会话 ID，也无法继续使用这个会话。

可以看到，表单解决了用户登录时提交凭据的问题，Session 和 Cookie 则用来维持登录状态。具体实现可以参考 [OWASP Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)。

## WebAuthn 认证

[WebAuthn（Web Authentication）](https://developer.mozilla.org/zh-CN/docs/Web/API/Web_Authentication_API) 是一套基于公钥密码学的 Web 身份认证标准。我们在网站上使用通行密钥（Passkey）登录时，手机或电脑可以通过指纹、面容或 PIN 码在本地验证用户身份，服务端则使用注册时保存的公钥验证签名。整个过程中，私钥和生物特征数据都不会发送给网站。

![WebAuthn 注册与登录流程](./images/webauthn.svg)

以给已有账号添加通行密钥为例，注册流程如下：

1. 服务端生成一个随机的一次性挑战值（`challenge`），连同账号标识、依赖方标识（RP ID）等参数返回给网页。
2. 网页调用 `navigator.credentials.create({ publicKey })`，浏览器检查当前网站是否有权使用该 RP ID。用户确认后，设备内置的认证器（Authenticator）或外接的 USB 安全密钥生成一对公私钥。
3. 网页将注册结果发送给服务端。服务端校验挑战值、网页来源（`origin`）和 RP ID 的哈希值等信息，验证通过后，将凭据 ID 和公钥与当前账号关联保存。

使用通行密钥登录的流程如下：

1. 服务端生成新的挑战值，网页获取登录参数后调用 `navigator.credentials.get({ publicKey })`。
2. 用户选择通行密钥并完成本地验证，认证器使用对应的私钥签名。网页将凭据 ID、签名和参与签名的数据发送给服务端。
3. 服务端根据凭据 ID 查找账号和公钥，校验挑战值、网页来源、RP ID 的哈希值和用户验证标志，并使用公钥验签。验证通过后，服务端为用户建立会话。

根据 [WebAuthn 规范](https://www.w3.org/TR/webauthn-3/#sctn-verifying-assertion)，登录时认证器会将以下两部分数据按字节拼接后签名：

```text
authenticatorData || SHA-256(clientDataJSON)
```

其中，`authenticatorData` 包含 RP ID 的哈希值、用户在场（UP）和用户验证（UV）等标志，`clientDataJSON` 包含操作类型、挑战值和网页来源。

每次登录的挑战值都不同，服务端校验并作废挑战值后，之前的签名就无法重放。浏览器还会限制凭据的使用范围，比如 `https://login.example.com` 可以使用 `example.com` 作为 RP ID，仿冒网站 `https://example.net` 则无法使用该 RP ID 下的凭据。

## 证书与密钥对认证

前面我们主要讨论了用户如何向网站证明自己的身份。我们在浏览器中访问一个网站时，浏览器也需要验证网站的身份。比如我们访问 `https://api.example.com`，浏览器需要确认与它建立连接的服务端确实有权使用 `api.example.com` 这个域名。

### 数字签名与数字证书

在 WebAuthn 认证中，网站在用户注册时就保存了公钥，后续登录时可以直接用这个公钥验证签名。而浏览器第一次访问一个网站时，通常并没有保存这个网站的公钥。如果直接使用对方发来的公钥验证签名，即使验证通过，也只能说明对方持有对应的私钥。

为了解决公钥和网站身份的关联问题，我们引入了**数字证书**。网站向证书颁发机构（CA，Certificate Authority）申请证书，CA 验证域名的控制权后，将域名、公钥、有效期等信息写入证书，并使用自己的私钥对这些信息进行签名。

浏览器和操作系统中预置了一组受信任的根证书。浏览器拿到网站证书和中间证书后，就可以沿着证书链逐级验证签名，直到受信任的根证书。除此之外，浏览器还要检查证书的有效期、用途以及证书中声明的[域名](https://www.rfc-editor.org/rfc/rfc9525.html)是否与访问的域名匹配。

### HTTPS 单向认证

以 [TLS 1.3](https://www.rfc-editor.org/rfc/rfc8446.html#section-2) 中使用证书认证和 ECDHE 密钥协商的完整握手为例，我们简化一下整个过程：

![HTTPS 单向认证流程](./images/https.svg)

1. 浏览器与服务端协商 TLS 版本、加密套件等参数，并交换各自的临时公钥。双方分别用自己的临时私钥和对方的临时公钥计算出相同的共享秘密，再派生出握手密钥。
2. 服务端发送证书链，并使用证书对应的私钥对包含本次握手消息摘要的数据进行签名，将签名放到 `CertificateVerify` 消息中。
3. 浏览器验证证书链和域名，再使用网站证书中的公钥验证签名，确认当前服务端持有对应的私钥。
4. 双方通过 `Finished` 消息校验握手过程的完整性。握手完成后，双方使用派生出的对称密钥加密传输 HTTP 请求和响应。

可以看到，浏览器通过验证证书链和域名确认网站的公钥，再通过验证服务端的握手签名确认对方持有对应的私钥。

### mTLS 双向认证

上述流程中，只有浏览器验证了服务端的身份。在服务间通信时，如果服务端也需要验证客户端的身份，就可以使用 mTLS（Mutual TLS）进行双向认证。

![mTLS 双向认证流程](./images/mtls.svg)

与单向认证相比，服务端在握手过程中多发送了一条 `CertificateRequest` 消息，要求客户端提供证书。客户端验证完服务端的身份后，也会发送自己的证书链，并使用私钥对握手相关数据进行签名。服务端验证证书链和签名后，就可以从证书中获取客户端的身份。

::: details 使用 OpenSSL 在本地验证 mTLS 双向认证

下面我们使用 OpenSSL 3.0 及以上版本在本地模拟这个过程。服务端使用 `localhost` 作为域名，客户端证书的通用名称（CN）为 `demo-client`。以下命令在同一个空目录中执行。

先生成 CA 私钥和自签名根证书：

```bash
openssl genrsa -out ca.key 2048
openssl req -new -x509 -key ca.key -out ca.crt -days 365 -sha256 \
  -subj "/CN=Demo CA" \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,keyCertSign,cRLSign"
```

生成服务端私钥和证书签名请求（CSR），然后使用上面的 CA 签发服务端证书：

```bash
openssl genrsa -out server.key 2048
openssl req -new -key server.key -out server.csr -subj "/CN=localhost"

cat > server.ext <<'EOF'
basicConstraints=CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectAltName=DNS:localhost
EOF

openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -extfile server.ext -out server.crt -days 30 -sha256
```

其中，`extendedKeyUsage` 指定证书用于服务端认证，`subjectAltName`（SAN）指定客户端访问时需要校验的域名。

同样的方式生成客户端证书，将证书用途设置为 `clientAuth`：

```bash
openssl genrsa -out client.key 2048
openssl req -new -key client.key -out client.csr -subj "/CN=demo-client"

cat > client.ext <<'EOF'
basicConstraints=CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=clientAuth
EOF

openssl x509 -req -in client.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -extfile client.ext -out client.crt -days 30 -sha256
```

接下来启动一个 HTTPS 服务，监听本机的 8443 端口。这里 [`-Verify`](https://docs.openssl.org/3.0/man1/openssl-s_server/) 中的 V 是大写的，表示要求客户端必须提供证书，`-verify_return_error` 表示证书验证失败时终止握手。

```bash
openssl s_server -accept 127.0.0.1:8443 -www -tls1_3 \
  -cert server.crt -key server.key -CAfile ca.crt \
  -Verify 1 -verify_return_error
```

另开一个终端，进入相同目录，使用客户端证书访问该服务：

```bash
printf 'GET / HTTP/1.0\r\n\r\n' | openssl s_client -quiet \
  -connect 127.0.0.1:8443 -servername localhost -verify_hostname localhost \
  -CAfile ca.crt -verify_return_error -cert client.crt -key client.key
```

可以看到客户端收到了 `HTTP/1.0 200 ok` 响应，服务端也打印出了客户端证书中的 `CN=demo-client`。我们再分别修改上面的客户端命令，看看双方的验证过程：

- 去掉 `-cert client.crt -key client.key`，客户端仍然可以验证服务端证书，但服务端会因为客户端没有提供证书而终止握手，客户端提示 `certificate required`。
- 保留客户端证书，将 `-verify_hostname localhost` 改为 `-verify_hostname wrong.example`，客户端发现证书中的域名与期望的域名不匹配，提示 `hostname mismatch`。

这里为了演示方便，在本机完成了证书的签发和使用。实际部署时，两个服务只需要各自的证书、私钥以及用于验证对方的 CA 证书，CA 私钥由签发证书的一方保管。

:::

同一个 CA 可以给多个服务签发证书。即使证书验证通过，服务端仍然需要判断调用方是否有权限访问相应的资源，这就涉及下一篇要介绍的[授权管理](./permission.md)。
