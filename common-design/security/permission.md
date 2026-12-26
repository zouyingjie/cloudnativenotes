# 授权管理

通过[身份认证](./auth.md)确认了用户的身份后，接下来就需要确定**用户可以对哪些资源执行哪些操作**。本篇我们介绍几种常用的访问控制方式，以及如何授权第三方应用访问我们的资源。

## ACL

ACL（Access Control List，访问控制列表）将权限记录在资源上。以 Linux 文件系统为例，我们可以通过 `chmod` 分别设置文件所有者、所属组和其他用户的读、写、执行权限。有时候我们只想把一个文件共享给某个用户，又不希望修改文件的所属组，这时就可以使用 [ACL](https://man7.org/linux/man-pages/man5/acl.5.html)。

假设我们生成了一份报表 `report.csv`，只有自己可以读写。现在需要让同事 `alice` 帮忙核对和修改报表，可以使用 [setfacl](https://man7.org/linux/man-pages/man1/setfacl.1.html) 单独给她增加读写权限。

下面我们在支持 ACL 并安装了 `acl` 工具包的 Linux 环境中做个实验。准备一个没有设置默认 ACL 的空目录，确保已有用户 `alice` 能够进入这个目录。我们使用另一个账号创建文件并设置权限。

```bash
touch report.csv
chmod 600 report.csv
setfacl -m u:alice:rw- report.csv
getfacl -c report.csv
```

[getfacl](https://man7.org/linux/man-pages/man1/getfacl.1.html) 输出的访问控制列表如下：

```text
user::rw-
user:alice:rw-
group::---
mask::rw-
other::---
```

其中 `user::rw-` 表示文件所有者有读写权限，`user:alice:rw-` 是我们刚刚增加的条目。可以看到，文件所属组和其他用户的权限都没有变化。

这里多了一个权限掩码（`mask`），它限定了指定用户、文件所属组和指定组所能获得的最大权限。我们把它改成只读，再看下输出：

```bash
setfacl -m m::r-- report.csv
getfacl -c report.csv
```

```text
user::rw-
user:alice:rw-             #effective:r--
group::---
mask::r--
other::---
```

虽然 `alice` 对应的条目仍然是 `rw-`，但和 `mask` 取交集之后，实际生效的权限（`effective`）就只剩下读了。文件所有者和 `other` 不受 `mask` 限制。

![Linux 文件 ACL 中 alice 的读写权限与 mask 取交集后变为只读](./images/acl-mask.svg)

这时如果使用 `ls -l report.csv` 查看文件权限，会看到 `-rw-r-----+`。其中表示组权限的三位显示的是 `mask`，文件所属组的权限仍然是 `group::---`。

由于修改 `mask` 还可能影响其他用户和组，如果只想把 `alice` 的权限改成只读，可以直接修改她的条目。报表核对完成后，再删除这个条目。

```bash
setfacl -n -m u:alice:r-- report.csv
setfacl -n -x u:alice report.csv
```

这里的 `-n` 表示保留原来的 `mask`。默认情况下，如果没有显式指定 `mask`，`setfacl` 会根据相关用户和组的权限重新计算它。

## RBAC

上面的例子中，我们把 `alice` 的权限记录在文件的 ACL 中。如果要给一个开发团队的所有成员分配一组相同的权限，比如查看 Pod、查看部署状态等，可以先把这些权限定义成一个角色，再把角色分配给相应的用户或用户组。这种方式称为 RBAC（Role-Based Access Control，基于角色的访问控制）。

以 [Kubernetes 的 RBAC](https://kubernetes.io/zh-cn/docs/reference/access-authn-authz/rbac/) 为例，假设我们允许开发人员 `alice` 查看 `demo` 命名空间下的 Pod，但不允许她删除 Pod。这里涉及两个对象：

- **Role** 定义可以对哪些资源执行哪些操作。
- **RoleBinding** 将角色绑定到用户、用户组或者 ServiceAccount。

![在 demo 命名空间中通过 RoleBinding 将 pod-reader 角色绑定给 alice](./images/kubernetes-rbac.svg)

我们将下面的配置保存为 `pod-reader.yaml`。

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: pod-reader
  namespace: demo
rules:
  - apiGroups: [""]
    resources: ["pods"]
    verbs: ["get", "list"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: alice-read-pods
  namespace: demo
subjects:
  - kind: User
    name: alice
    apiGroup: rbac.authorization.k8s.io
roleRef:
  kind: Role
  name: pod-reader
  apiGroup: rbac.authorization.k8s.io
```

这里的 `apiGroups: [""]` 表示核心 API 组。我们使用 `kubectl get pods` 查看 Pod 列表时，对应的操作是 `list`，指定一个 Pod 名称查看详情时，对应的操作才是 `get`。

在启用了 RBAC 并且已经创建了 `demo` 命名空间的测试集群中，应用上述配置后，可以通过 [kubectl auth can-i](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_auth/kubectl_auth_can-i/) 检查权限。`--as=alice` 表示以 `alice` 的身份进行检查，执行命令的账号需要有相应的模拟用户权限。

```bash
kubectl apply -f pod-reader.yaml

kubectl auth can-i list pods -n demo --as=alice                    # yes
kubectl auth can-i delete pods -n demo --as=alice                  # no
kubectl auth can-i get pods --subresource=log -n demo --as=alice   # no
kubectl auth can-i list pods -n default --as=alice                 # no
```

上面的结果假设没有其他授权。可以看到，能够查看 Pod 并不代表能够查看它的日志。在 Kubernetes 中，日志是 Pod 的子资源，需要单独授予 `pods/log` 的 `get` 权限。

如果多个命名空间都需要这个角色，我们可以将规则定义成一个 **ClusterRole**，然后在各个命名空间中分别通过 **RoleBinding** 引用它。这样规则只需要定义一次，授权范围仍然限定在各自的命名空间中。如果通过 **ClusterRoleBinding** 绑定这个 ClusterRole，查看 Pod 的权限就会覆盖所有命名空间。

Kubernetes 的 RBAC 权限是累加的。比如 `alice` 所在的用户组已经有了删除 Pod 的权限，再为她绑定 `pod-reader` 也不会收回原有的删除权限。

## ABAC

[ABAC（Attribute-Based Access Control，基于属性的访问控制）](https://csrc.nist.gov/pubs/sp/800/162/upd2/final) 根据用户、资源、操作以及环境等属性来判断是否允许访问。

比如我们只允许员工查看本部门的报表，就可以将员工所属的部门和报表所属的部门作为两个属性，只有两者相同时才允许查看。员工调到其他部门后，能够查看的报表也就随之发生了变化。

## OAuth 2.0

上面的例子中，我们讨论了系统如何判断一个用户有没有权限访问某个资源。有时候，我们还需要允许一个应用代替自己去访问另外一个系统中的资源。

比如我们在一个照片打印网站（PhotoPrinter）上冲印照片，照片保存在网盘中。打印网站只需要读取我们选中的几张照片。如果直接把网盘的用户名和密码交给它，它就有可能查看、修改甚至删除网盘中的其他文件。

[RFC 6749](https://www.rfc-editor.org/rfc/rfc6749.html) 定义的 OAuth 2.0 授权框架就可以用来解决这类问题。以上面的例子来看，整个过程中有四个角色：

| 角色 | 对应的用户或服务 | 职责 |
| --- | --- | --- |
| 资源所有者（Resource Owner） | 我们 | 决定是否允许打印网站读取照片 |
| 客户端（Client） | PhotoPrinter | 申请授权，获取访问令牌并调用网盘 API |
| 授权服务器（Authorization Server） | 网盘的授权服务 | 认证用户、确认授权范围并签发令牌 |
| 资源服务器（Resource Server） | 网盘的照片服务 | 校验访问令牌和访问权限，返回照片 |

### 授权码模式

这里的客户端指的是打印网站。打印网站的开发人员需要事先在网盘的开放平台上注册应用，填写授权回调地址（`redirect_uri`）。注册成功后，网盘为应用分配一个 `client_id`，还可以为它生成一个由打印网站服务端保管的 `client_secret`，用于验证客户端的身份。

::: details GitHub 注册 OAuth App 示例

各个平台的注册过程大同小异，下面是 [GitHub 注册 OAuth App](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/creating-an-oauth-app) 的界面。

<img src="./images/github-oauth-app.png" alt="GitHub OAuth App 注册页面中的应用名称、主页和授权回调地址" width="440" />

:::

以授权码模式（Authorization Code）为例，我们在打印网站上选择从网盘导入照片，整个流程如下：

![用户通过浏览器授权，PhotoPrinter 用授权码换取访问令牌，再向网盘请求照片](./images/oauth-code.svg)

1. 打印网站将浏览器重定向到网盘的授权页面，带上 `client_id`、回调地址和申请的权限范围（`scope`）等信息。这里假设网盘用 `photos.read` 表示读取照片的权限。
2. 网盘根据 `client_id` 查找应用，检查回调地址是否与注册时填写的地址一致。我们在网盘上登录，选择照片并同意授权。
3. 网盘将浏览器重定向回打印网站，在回调地址中带上授权码（`code`），并原样返回打印网站发起请求时生成的随机值 `state`。
4. 打印网站校验 `state`，确认回调对应本次授权请求。然后由打印网站的服务端向网盘的授权服务器提交授权码，换取访问令牌（Access Token）。
5. 打印网站携带访问令牌调用网盘 API，网盘校验通过后返回照片。

可以看到，**通过浏览器传递的是授权码，打印网站用来访问照片的是访问令牌**。授权码的有效期很短，只能使用一次。整个过程中，我们只需要在网盘上登录，打印网站拿不到网盘的密码。

### PKCE

上面第 3 步的授权码会经过浏览器。为了防止其他应用截获授权码后拿它去换取令牌，[RFC 7636](https://www.rfc-editor.org/rfc/rfc7636.html) 在授权码流程中增加了一次校验，称为 PKCE（Proof Key for Code Exchange）。

![PKCE 中客户端提交 code_challenge，授权服务器根据 code_verifier 重新计算并比较摘要](./images/oauth-pkce.svg)

以图中的 `S256` 方式为例，打印网站每次发起授权时，都会生成一个随机字符串 `code_verifier`，自己保留原文，将计算得到的摘要 `code_challenge` 发给网盘。网盘把这个摘要和签发的授权码关联起来。

换取访问令牌时，打印网站将授权码和原文一起提交给网盘。网盘重新计算摘要，与之前保存的值进行比较。这样即使其他应用拿到了授权码，缺少对应的 `code_verifier` 也无法换取令牌。

移动端 App、纯前端应用等公共客户端无法安全保管固定的 `client_secret`。按照 [RFC 9700](https://www.rfc-editor.org/rfc/rfc9700.html#section-2.1.1) 的要求，公共客户端使用授权码模式时必须使用 PKCE，能够保管密钥的机密客户端也推荐使用。

### 访问令牌和刷新令牌

打印网站拿到访问令牌后，就可以按照上一篇介绍的 [Bearer 认证](./auth.md#bearer-认证)方式向网盘请求照片了。

```http
GET /photos/1001 HTTP/1.1
Host: api.drive.example
Authorization: Bearer <access-token>
```

除了校验 `photos.read` 权限，网盘还需要检查这张照片是否在我们授权打印网站读取的那几张照片中。

假设打印网站下载照片的过程中，访问令牌过期了。如果授权服务器之前还签发了刷新令牌（Refresh Token），打印网站就可以用它换取新的访问令牌，无需我们再次打开授权页面。

![打印网站用访问令牌请求照片，过期后用刷新令牌向授权服务器换取新的访问令牌](./images/oauth-refresh.svg)

可以看到，访问令牌提交给照片服务，刷新令牌只提交给授权服务。如果刷新令牌也过期了，或者我们已经撤销了授权，打印网站就需要重新申请授权。

### 客户端凭据模式

打印网站读取网盘中的照片，需要我们授权。如果打印网站的后台任务定期向耗材供应商查询相纸库存，供应商可以直接把查询库存的权限授予打印网站，这个过程就不需要用户参与了。

这种方式称为[客户端凭据模式（Client Credentials）](https://www.rfc-editor.org/rfc/rfc6749.html#section-4.4)，只适用于能安全保管凭据的机密客户端。打印网站用供应商分配的客户端凭据申请访问令牌，然后携带令牌调用库存 API。令牌过期后，后台任务使用客户端凭据重新申请即可。

### 设备授权模式

我们在电视上登录视频应用时，经常会看到电视上显示一个网址和一串短码，提示我们使用手机完成授权。[RFC 8628](https://www.rfc-editor.org/rfc/rfc8628.html) 定义的设备授权模式（Device Authorization Grant）就适用于这类不方便输入账号密码的设备。

![电视保存 device_code，用户用手机输入 user_code，电视轮询获取访问令牌](./images/oauth-device.svg)

授权服务器会返回两个码。电视上的应用保留设备码（`device_code`），用它定期向授权服务器查询授权结果。另一个较短的用户码（`user_code`）和验证地址一起显示在电视上。

我们用手机打开验证地址，输入用户码，登录并确认要授权的设备和权限。电视上的应用再次查询时，就可以拿到访问令牌了。

### 隐式授权模式和密码模式

在一些早期的 OAuth 2.0 应用中，我们还会看到隐式授权模式（Implicit）和密码模式（Resource Owner Password Credentials）。

![隐式授权模式通过浏览器直接返回访问令牌，授权码模式通过令牌接口换取令牌](./images/oauth-implicit.svg)

隐式授权模式直接在回调地址的片段（`#` 后面的部分）中返回访问令牌，令牌经过浏览器时存在泄露和重放的风险。现在推荐使用授权码模式并结合 PKCE。

密码模式则需要我们把网盘的用户名和密码交给打印网站，由打印网站拿着密码申请访问令牌。这样一来，第三方应用接触到了用户的密码，也很难支持多因素认证。[RFC 9700](https://www.rfc-editor.org/rfc/rfc9700.html#section-2.4) 已明确要求不得使用这种模式。

## OpenID Connect

前面我们已经登录了打印网站，只需要授权它读取网盘中的照片。如果希望直接使用网盘账号登录打印网站，打印网站还需要确认我们使用的是哪个网盘账号。

[OpenID Connect（OIDC）](https://openid.net/specs/openid-connect-core-1_0.html) 在 OAuth 2.0 的基础上增加了身份认证的能力。仍然以授权码模式为例，打印网站在申请授权时，将 `openid` 加入 `scope`，换取令牌时就可以同时拿到 ID Token 和 Access Token。

- 打印网站[验证 ID Token](https://openid.net/specs/openid-connect-core-1_0.html#IDTokenValidation) 的签名、签发方、接收方和有效期等信息后，可以根据签发方（`iss`）和用户标识（`sub`）关联本地账号，建立登录会话。
- 如果我们同时授予了 `photos.read` 权限，打印网站还可以使用 Access Token 调用网盘 API 读取照片。

一个系统信任另一个系统对用户身份的认证结果，这种方式称为**联合身份认证（Federated Authentication）**。比如公司内部的业务系统通过 [OIDC 接入 Casdoor](https://casdoor.org/docs/how-to-connect/oidc-client/)，Casdoor 又支持[钉钉登录](https://github.com/casdoor/casdoor/blob/master/idp/dingtalk.go)。员工使用钉钉登录后，Casdoor 将钉钉账号与本地账号关联起来，业务系统通过 Casdoor 确认员工身份。

如果多个业务系统都能复用员工在 Casdoor 的登录会话，就可以实现[单点登录](./roadmap.md#单点登录-sso)。员工在各个系统中的权限仍然由相应的业务系统管理。
