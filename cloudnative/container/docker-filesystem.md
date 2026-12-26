# 容器基础技术：文件系统

前面介绍 [Mount namespace](docker-namespace.md#mount-namespace) 时，我们在子进程中重新挂载了 `/proc`。这时执行 `ps` 命令只能看到当前 PID namespace 下的进程，但依然可以访问和修改宿主机上刚才编写的源文件。

平时我们在 Ubuntu 上启动一个 Alpine 容器，进入容器后执行 `ls /`，看到的却是 Alpine 的目录和文件。本篇我们就来看下容器的根文件系统（rootfs）是如何实现的。

## 镜像与容器

我们先基于 BusyBox 制作一个镜像，往 `/etc/app.conf` 文件中写入一行配置。

```bash
docker build -t notes-fs:v1 - <<'EOF'
FROM busybox:1.37
RUN echo port=8080 > /etc/app.conf
EOF
```

用这个镜像启动一个容器 A，修改下配置，然后退出容器。

```bash
$ docker run --name notes-fs-a -it notes-fs:v1 sh
/ # echo debug=true >> /etc/app.conf
/ # cat /etc/app.conf
port=8080
debug=true
/ # exit
```

接下来用同一个镜像启动容器 B，查看配置文件的内容。

```bash
$ docker run --rm notes-fs:v1 cat /etc/app.conf
port=8080
```

可以看到，在 A 中修改配置并没有影响到 B。我们再启动原来的容器 A。

```bash
$ docker start -ai notes-fs-a
/ # cat /etc/app.conf
port=8080
debug=true
/ # exit
```

这时可以看到之前追加的 `debug=true`。上面我们执行了两次 `docker run`，分别创建了 A、B 两个容器，而 `docker start` 启动的是已经存在的容器 A。通过 [docker diff](https://docs.docker.com/reference/cli/docker/container/diff/) 还可以查看容器创建后文件的变更情况。

```bash
$ docker diff notes-fs-a | grep app.conf
C /etc/app.conf
```

其中 C 表示修改（Changed），另外还有 A 表示新增（Added），D 表示删除（Deleted）。实验完成后执行 `docker rm notes-fs-a` 删除容器，刚才的修改也就随之丢失了。

要实现上述文件的隔离，最简单的做法就是每创建一个容器，便将镜像中的文件拷贝一份。假设镜像解压后有 1 GB，在同一台机器上启动 100 个容器，光是这些副本就要占用 100 GB 的磁盘空间。

实际使用中，大部分文件在容器运行期间都不会发生变化。比如上面的例子，我们只修改了一个配置文件。因此，这 100 个容器可以共用一份只读的镜像文件，每个容器再单独分配一个[可写层](https://docs.docker.com/engine/storage/drivers/)，用来保存各自的修改。

## Union File System

联合文件系统（Union File System）可以将多个目录合并起来，对外提供一个统一的目录视图。下面我们以 Linux 下的 [OverlayFS](https://docs.kernel.org/filesystems/overlayfs.html) 为例，模拟前面两个容器共用一份镜像的场景。

### 挂载 OverlayFS

下面的实验在支持 OverlayFS 的 Linux 测试机上就可以完成，不需要安装 Docker。我们在同一个文件系统（比如 ext4）上创建如下几个目录。

```bash
$ lab=$(mktemp -d ./overlay.XXXXXX)
$ cd "$lab"
$ mkdir -p base/etc app/etc upper-a work-a a upper-b work-b b
$ echo hello > base/etc/motd
$ echo port=80 > base/etc/app.conf
$ echo port=8080 > app/etc/app.conf
```

这里我们在 `base` 和 `app` 目录下分别放了一个 `etc/app.conf` 文件，端口号分别为 80 和 8080。然后执行两次 `mount` 命令。

```bash
$ sudo mount -t overlay overlay -o lowerdir=app:base,upperdir=upper-a,workdir=work-a a
$ sudo mount -t overlay overlay -o lowerdir=app:base,upperdir=upper-b,workdir=work-b b
```

命令中几个参数的含义如下。

- **lowerdir**，下层目录，可以指定多个，用 `:` 分隔。这里两次挂载共用了 `app` 和 `base`，通过挂载点访问时这两层都是只读的。
- **upperdir**，上层目录，用来保存我们对文件所做的修改。这里 A 和 B 分别使用 `upper-a` 和 `upper-b`。
- **workdir**，OverlayFS 工作时用到的临时目录。挂载前要准备一个空目录，和对应的 `upperdir` 在同一个文件系统上。
- **a、b**，挂载点，也就是我们经常在 OverlayFS 相关资料中看到的 `merged` 目录。

挂载完成后，我们先看下 `a` 目录中的文件。

```bash
$ ls a/etc
app.conf  motd
$ cat a/etc/motd
hello
$ cat a/etc/app.conf
port=8080
$ ls -A upper-a
```

可以看到，`base/etc` 下的 `motd` 和 `app/etc` 下的 `app.conf` 都出现在了 `a/etc` 目录中，而 `upper-a` 目录还是空的。

对于同名的普通文件，OverlayFS 优先使用上层的文件。`lowerdir` 中越靠左的目录，所在的层越靠上。这里我们指定了 `lowerdir=app:base`，因此读到的是 `app/etc/app.conf` 中配置的 8080 端口。

### 写时复制

和前面的例子一样，我们往 `a/etc/app.conf` 里追加一行配置，然后分别查看几个目录下的文件内容。

```bash
$ echo debug=true >> a/etc/app.conf
$ cat upper-a/etc/app.conf
port=8080
debug=true
$ cat app/etc/app.conf
port=8080
$ cat b/etc/app.conf
port=8080
```

可以看到，原来为空的 `upper-a` 目录下多了一个 `etc/app.conf` 文件，里面既有我们刚刚追加的 `debug=true`，也有原来的 `port=8080`。

这是因为第一次以追加方式打开 `a/etc/app.conf` 时，OverlayFS 会先将 `app/etc/app.conf` 拷贝到 `upper-a/etc/app.conf`，这个过程叫做 **copy_up**。之后追加的内容就写到这份文件中。后续再读写 `a/etc/app.conf`，访问的都是 `upper-a` 中的文件，无需再次拷贝。这就是**写时复制**（Copy on Write，CoW）。

![A 和 B 读取同一个配置文件时，A 读自己的可写层，B 仍然读共享的镜像层](./images/overlayfs.svg)

对于新建的文件，OverlayFS 直接将其写入上层目录。比如我们在 `a` 目录下新建一个 `app.pid` 文件。

```bash
$ echo 1234 > a/app.pid
$ cat upper-a/app.pid
1234
$ ls b/app.pid
ls: cannot access 'b/app.pid': No such file or directory
```

### 删除文件

`etc/motd` 文件只存在于下层目录 `base` 中。下面我们通过挂载点 `a` 删除该文件，再分别查看 `a`、`b` 和 `base` 目录下的文件。

```bash
$ rm a/etc/motd
$ ls a/etc
app.conf
$ cat b/etc/motd
hello
$ cat base/etc/motd
hello
```

可以看到，`a/etc` 目录下只剩下了 `app.conf`，`base/etc/motd` 依然存在，通过 `b/etc/motd` 也可以正常读取。

删除下层文件时，OverlayFS 会在上层目录中做一个删除标记，叫做 **whiteout**。查找文件时一旦遇到这个标记，OverlayFS 就不会再往下查找同名文件了。

比如执行 `ls -l upper-a/etc/motd`，在使用字符设备做标记的系统上，可以看到一个主、次设备号均为 0 的字符设备文件。OverlayFS 也支持用带有特殊扩展属性的空文件来做标记。

实验完成后，卸载这两个挂载点。此时 `a` 和 `b` 又变回了两个空目录，刚才新增和修改的文件依然保存在 `upper-a` 中。

```bash
$ sudo umount a
$ sudo umount b
$ ls -A a
$ ls -A b
$ cat upper-a/app.pid
1234
$ cd -
```

## 容器的根文件系统

我们再看下前面用到的 BusyBox 和 `notes-fs:v1` 两个镜像的分层信息。如果本地还没有 BusyBox 镜像，先执行 `docker pull busybox:1.37`。

```bash
docker image inspect busybox:1.37 --format '{{json .RootFS.Layers}}'
docker image inspect notes-fs:v1 --format '{{json .RootFS.Layers}}'
```

对比两个镜像的输出，后者在 BusyBox 的基础上多了一层，记录了我们执行 `RUN echo port=8080 > /etc/app.conf` 所做的修改。

我们从镜像仓库拉取镜像时，每个[镜像层](https://github.com/opencontainers/image-spec/blob/main/layer.md)记录的都是相对于前面各层的文件变更。比如在一层中添加了 `/etc/motd`，下一层又把它删了，那么后一层的归档文件中就会有一个 `etc/.wh.motd`。它和前面看到的 whiteout 起到同样的作用，只是存储格式有所不同。

以 OverlayFS 为例，镜像各层解包后的目录就相当于前面实验中的 `app` 和 `base`。创建容器时，再为每个容器准备单独的可写层和工作目录，将合并后的目录作为容器的[根文件系统](https://github.com/opencontainers/runtime-spec/blob/main/config.md#root)。

### 切换根目录

准备好根文件系统后，还需要让容器内的进程将其当作自己的 `/`。最简单的方式是使用 `chroot`，它可以修改进程的根目录。比如下面的例子，将 BusyBox 镜像中的文件导出到 `rootfs` 目录，然后以该目录为根目录启动一个 Shell。

```bash
mkdir rootfs
docker create --name notes-rootfs busybox:1.37
docker export notes-rootfs | tar -xf - -C rootfs
docker rm notes-rootfs

sudo chroot rootfs /bin/sh
```

此时在 Shell 中执行 `ls /`，看到的就是 BusyBox 镜像中的目录，而不是宿主机的了。

但 `chroot` 只是改变了进程查找路径的起点，宿主机原来的挂载点依然存在，拥有特权的进程有办法逃逸出去。因此容器运行时（比如 runc）默认使用的是 [pivot_root](https://man7.org/linux/man-pages/man2/pivot_root.2.html) 系统调用，大致过程如下：

1. 创建新的 Mount namespace，将挂载传播方式改为不会影响宿主机。
2. 挂载容器的根文件系统，以及 `/proc`、`/dev` 等。
3. 通过 `pivot_root` 将容器的根文件系统切换为当前 Mount namespace 的根挂载点。
4. 卸载原来的根文件系统，这样容器内就看不到宿主机的文件了。

回到前面的例子，如果分别用 `a` 和 `b` 作为两个容器的根目录，那么在两个容器内访问 `/etc/app.conf`，就相当于在宿主机上分别访问 `a/etc/app.conf` 和 `b/etc/app.conf`。

镜像中除了配置文件，还包含了应用程序及其依赖的文件，比如启动 BusyBox 容器时执行的 `/bin/sh` 就来自 BusyBox 镜像。这样在同一个 Linux 内核上，就可以运行不同发行版的用户态程序了。

> 很多介绍 Docker 的文章会到 `/var/lib/docker/overlay2` 下查看这些目录。从 Docker Engine 29.0 开始，全新安装时默认使用 [containerd image store](https://docs.docker.com/engine/storage/containerd/)，从老版本升级上来的环境可能仍在使用 `overlay2`。具体可以通过 `docker info` 查看。

OverlayFS 的 copy_up 是以文件为单位的。比如镜像中有一个 1 GiB 的文件 `/data/index.db`，即使我们只修改其中的 4 KiB 数据，第一次原地修改时通常也需要将整个文件拷贝到可写层。对于数据库这类需要频繁读写且数据要保留的应用，我们通常会把数据目录单独挂载到 [Volume](https://docs.docker.com/engine/storage/volumes/) 上。

下一篇介绍早期 Docker 使用的 [Device Mapper](docker-devicemapper.md)，作为选读内容，也可以直接跳到 [Docker 最佳实践](docker.md)。
