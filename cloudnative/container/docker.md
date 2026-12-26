# Docker 最佳实践

前面几篇介绍了容器的基本原理，本篇我们回到日常开发，以一个 Java 服务为例，对编写 Dockerfile 和使用镜像的一些最佳实践做简要总结。

假设有一个订单服务 order-service，使用 Spring Boot 开发，JDK 版本为 21，通过 Maven 管理依赖，执行 `mvn package` 后会生成 `target/app.jar`。项目的目录结构如下：

```text
.
├── Dockerfile
├── pom.xml
└── src
    ├── main
    └── test
```

## 镜像构建

### 统一编译环境

开发中经常会遇到这样的情况，代码在自己的机器上编译运行都没问题，提交后在 Jenkins 上却编译不过。一个常见的原因就是两边的 JDK 或 Maven 版本不一致。解决办法是使用一个统一的镜像来编译程序，这样无论在哪台机器上执行，编译环境都是一样的。

```dockerfile
FROM maven:3-eclipse-temurin-21
WORKDIR /app
COPY pom.xml ./
COPY src/ ./src/
RUN mvn -B package
ENTRYPOINT ["java", "-jar", "/app/target/app.jar"]
```

这个 Dockerfile 可以正常工作，但最终的镜像中除了 `app.jar`，还包含了 Maven、JDK、源代码以及编译时下载的各种依赖，这些在运行时都是不需要的。镜像过大会影响拉取和部署的速度，多余的工具和源代码也会带来安全隐患。

### 多阶段构建

Docker 从 17.05 版本开始支持[多阶段构建](https://docs.docker.com/build/building/multi-stage/)（Multi-stage builds），可以在一个 Dockerfile 中使用多个 `FROM` 指令，将编译和运行分开。

```dockerfile
# syntax=docker/dockerfile:1

# 编译阶段
FROM maven:3-eclipse-temurin-21 AS builder
WORKDIR /app
COPY pom.xml ./
COPY src/ ./src/
RUN --mount=type=cache,target=/root/.m2/repository mvn -B package

# 运行阶段
FROM eclipse-temurin:21-jre
WORKDIR /app
COPY --from=builder /app/target/app.jar ./
USER 10001:10001
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
CMD ["--server.port=8080"]
```

第一个阶段命名为 `builder`，负责编译打包；第二个阶段只包含 JRE，通过 `COPY --from=builder` 将 jar 包拷贝过来。最终的镜像以最后一个阶段为准，前面阶段的内容不会包含在内。

仅从基础镜像来看，amd64 架构下 `maven:3-eclipse-temurin-21` 压缩后约 261 MB，而 `eclipse-temurin:21-jre` 约 116 MB，再加上不需要打包 Maven 依赖和源代码，镜像会小很多。

如果编译出现问题，需要查看编译阶段的文件，可以通过 `--target` 参数只构建到 `builder` 阶段：

```bash
docker build --target builder -t order-service:builder .
```

### 基础镜像的选择

选择基础镜像时，通常需要考虑以下几点：

- **来源可靠**：优先使用官方镜像，或者由团队统一维护的基础镜像。
- **体积尽量小**：比如运行 Java 程序只需要 JRE，就没必要使用 JDK 镜像。
- **版本明确**：避免使用 `latest`，否则今天和下个月构建出来的镜像，用的可能是不同的 JDK 版本。需要注意的是，`21-jre` 这样的 tag 也会随着小版本升级而更新，如果要求每次构建完全一致，可以[指定镜像的 digest](https://docs.docker.com/build/building/best-practices/#pin-base-image-versions)，代价是需要自己定期更新。

镜像也不是越小越好，过于精简可能会缺少运行时的依赖。比如订单服务要导出带中文的 PDF，如果基础镜像中没有中文字体，程序可以正常启动，但导出的文件中文会变成一堆方框，这类问题往往上线后才会被发现。

### 利用构建缓存

Docker 构建镜像时，如果某一步的指令和涉及的文件都没有变化，就会直接使用缓存。而一旦某一步的缓存失效，后面的步骤都需要重新执行。因此编写 Dockerfile 时，**要把不常变化的步骤放在前面，经常变化的步骤放在后面**。比如安装系统工具应该放在拷贝源代码之前，否则每改一行代码都要重新安装一遍。

对于 Maven 依赖，只要修改了 `src` 下的代码，`mvn package` 就需要重新执行，如果每次都重新下载依赖会非常耗时。前面 Dockerfile 中的 `--mount=type=cache` 就是用来解决这个问题的，它会将 Maven 的本地仓库[缓存](https://docs.docker.com/build/cache/optimize/#use-cache-mounts)在构建机器上，下次构建时可以直接使用。

如果 CI 每次都分配一台全新的机器来构建，本地缓存就不起作用了，这时可以搭建一个 Maven 私服，减少从公网下载依赖的时间。

### 使用 .dockerignore

执行 `docker build` 时，项目目录下除了源代码，往往还有 Git 信息、IDE 配置、本地编译产物等文件。和 `.gitignore` 类似，可以通过 [.dockerignore](https://docs.docker.com/build/concepts/context/#dockerignore-files) 文件将它们排除在外：

```text
.git
.idea
target
*.log
.env
```

这样一方面可以减少构建时需要传输的文件，另一方面也避免使用 `COPY . .` 时，将 `.env` 这类包含密码的文件拷贝到镜像中。

### 减少镜像层的体积

在[容器文件系统](docker-filesystem.md)中提到过，删除下层的文件只是在上层做一个标记，原来的文件依然存在。因此下面的写法并不会让镜像变小：

```dockerfile
RUN apt-get update && apt-get install -y curl
RUN rm -rf /var/lib/apt/lists/*
```

正确的做法是将安装和清理放在同一条 `RUN` 指令中：

```dockerfile
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*
```

当然也没必要为了减少层数，把所有命令都合并到一起，这样任何一处改动都会导致整条指令重新执行，反而浪费了构建缓存。

### 避免泄露敏感信息

同样的道理，密码、私钥等敏感信息一旦拷贝到镜像中，即使后面删除了，依然可以从之前的层中找到。通过 `ARG` 和 `ENV` 传递也不安全，使用 `docker history` 或者 `docker inspect` 就可能看到。

比如从公司的 Maven 私服下载依赖时，`settings.xml` 中通常配置了用户名和密码。这时可以使用 [BuildKit Secret](https://docs.docker.com/build/building/secrets/)，文件只在执行当前 `RUN` 指令时挂载，不会保存到镜像中。

```dockerfile
RUN --mount=type=secret,id=maven_settings,required=true \
    --mount=type=cache,target=/root/.m2/repository \
    mvn -B -s /run/secrets/maven_settings package
```

构建时指定文件所在的位置：

```bash
docker build --secret id=maven_settings,src="$HOME/.m2/settings.xml" -t order-service:v1 .
```

## 容器运行

### ENTRYPOINT 和 CMD

`ENTRYPOINT` 用来指定容器启动时执行的程序，`CMD` 用来指定默认参数。`docker run` 时在镜像名后面添加的参数会替换掉 `CMD`，比如：

```bash
# 使用默认参数，监听 8080 端口
docker run --rm order-service:v1

# 替换默认参数，监听 9090 端口
docker run --rm order-service:v1 --server.port=9090
```

### 优雅退出

执行 `docker stop` 时，Docker 会先给容器内 PID 为 1 的进程发送 `SIGTERM` 信号，默认等待 10 秒，如果进程还没有退出就强制杀死。应用可以在收到 `SIGTERM` 后，处理完正在执行的请求再退出。

如果启动前需要做一些初始化工作，通常会使用脚本来启动程序，这时很容易出现问题。比如下面的 `entrypoint.sh`：

```sh
#!/bin/sh
set -e

# 初始化工作
...

java -jar /app/app.jar "$@"
```

此时 PID 为 1 的是 Shell，Java 程序只是它的子进程，而 Shell 默认不会将信号转发给子进程。结果就是每次发布，订单服务都要等上 10 秒然后被强制杀死，正在处理的请求也会失败。

解决办法是在最后一行加上 `exec`，用 Java 进程替换掉当前的 Shell，这样 Java 进程的 PID 就是 1，可以直接收到信号。

```sh
exec java -jar /app/app.jar "$@"
```

同样的，`ENTRYPOINT` 要使用数组的形式，如果写成 `ENTRYPOINT java -jar /app/app.jar`，Docker 会通过 `/bin/sh -c` 来启动程序，也可能遇到同样的问题，并且 `CMD` 中的参数也会失效。

### 使用非 root 用户

容器默认以 root 用户运行，如果没有启用 [User namespace](docker-namespace.md#user-namespace)，容器内的 root 就是宿主机上的 root，一旦程序存在漏洞被攻击，风险会很大。大多数 Web 服务并不需要 root 权限，因此应该通过 `USER` 指令切换到普通用户。

这里建议使用数字 ID，比如 `USER 10001:10001`。因为在 Kubernetes 中设置 `runAsNonRoot: true` 时，如果镜像中使用的是用户名，Kubernetes 无法判断其是否为 root，会拒绝启动容器。

切换用户后要注意目录权限，如果程序需要写日志或者临时文件，要事先为该用户分配相应目录的写权限。

### 设置资源限制

生产环境中的容器都应该设置资源限制，避免某个服务出现问题时影响同一台机器上的其他服务。

```bash
docker run -d --cpus=1 --memory=2g order-service:v1
```

上述参数最终会写入到 [cgroup](docker-cgroups.md) 的 `cpu.max` 和 `memory.max` 文件中。对于 Java 程序，还需要关注堆内存的设置。JDK 21 可以识别容器的内存限制，但默认最大堆内存只有其 1/4，也就是说给容器分配了 2 GiB 内存，堆最多只能使用 512 MiB。可以通过 `MaxRAMPercentage` 参数进行调整：

```dockerfile
ENTRYPOINT ["java", "-XX:MaxRAMPercentage=70", "-jar", "/app/app.jar"]
```

这个值也不能设置得过大，因为除了堆内存，元空间、线程栈、堆外内存也都会计入容器的内存使用，要预留一定的空间，否则容器可能会因为 OOM 被杀死。

### 一个容器一个应用

不要将多个应用放到同一个容器中。比如把订单服务和 MySQL 放在一起，每次升级订单服务都要重启数据库，也没办法单独对订单服务进行扩容。

需要注意的是，一个应用不等于一个进程。像 Nginx 有一个 Master 进程和多个 Worker 进程，它们属于同一个应用，放在一个容器中是合理的。

## 镜像管理

### 记录版本信息

线上出现问题时，首先要确认的就是当前运行的是哪个版本的代码。除了在 [CI/CD 最佳实践](../devops/cicd.md#镜像标记规范)中介绍的使用 tag 进行标记外，还可以通过 `LABEL` 将 Git 提交记录写入到镜像中。

```dockerfile
ARG GIT_COMMIT
LABEL org.opencontainers.image.revision=$GIT_COMMIT
```

构建时传入当前的 Commit ID，之后就可以通过 `docker image inspect` 命令查看了：

```bash
$ docker build --build-arg GIT_COMMIT=$(git rev-parse HEAD) -t order-service:v1 .
$ docker image inspect --format '{{ json .Config.Labels }}' order-service:v1
```

这样即使镜像被重新打了 tag，依然可以找到对应的代码。正式发布的镜像应该统一由 CI/CD 流水线构建，避免将本地未提交的代码打包进去。

### 镜像检查

最后，可以将对镜像的检查纳入到 CI/CD 流水线中，常用的工具有：

- **[hadolint](https://github.com/hadolint/hadolint)**：对 Dockerfile 做静态检查，发现不符合最佳实践的写法。
- **[Trivy](https://github.com/aquasecurity/trivy)**：扫描镜像中的系统软件包和应用依赖，发现已知的安全漏洞。

基础镜像的漏洞会不断被发现，因此即使代码没有变化，也应该定期更新基础镜像并重新构建。
