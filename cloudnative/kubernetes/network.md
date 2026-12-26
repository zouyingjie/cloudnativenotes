# 网络原理

Kubernetes 最复杂的部分应该是网络和存储。本篇我们先介绍 Linux 网络相关的知识，再以 Flannel 和 Calico 为例，看下不同节点上的 Pod 是如何通信的，最后介绍 Service、DNS 以及集群外部访问服务的过程。

## 网络基础概念

### Linux Network Stack

下图是 Linux 网络栈。主机发送数据时，数据由应用层依次经过传输层、网络层和链路层，接收数据时则相反。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/250827-network-stack.png)

[图片来源](https://maxnilz.com/docs/004-network/006-linux-rx-v0/)

### Netfilter 

[Netfilter](https://www.netfilter.org/) 是 Linux 内核提供的一个框架，它允许以自定义处理程序的形式实现各种与网络相关的操作。 Netfilter 为数据包过滤、网络地址转换和端口转换提供了各种功能和操作，这些功能和操作提供了引导数据包通过网络并禁止数据包到达网络中的敏感位置所需的功能。

简单来说，netfilter 在网络层提供了 5 个钩子（hook），当网络包在网络层传输时，可以通过 hook 注册回调函数来对网络包做相应的处理，hook 如图所示：

![Netfilter 处理数据包的 5 个 hook](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/n8s-network-01.png)

图片来自 [Connecting some of the dots between Nftables, Iptables and Netfilter](https://www.teldat.com/blog/en/nftables-and-netfilter-hooks-via-linux-kernel/)

Netfilter 提供的 5 个 hook 分别是：

- **​​PreRouting**：路由前触发。设备只要接收到数据包，无论是否真的发往本机，都会触发此hook。一般用于目标网络地址转换（Destination NAT，DNAT）。
  
- **Input**：收到报文时触发。报文经过 IP 路由后，如果确定是发往本机的，将会触发此hook，一般用于加工发往本地进程的数据包。
  
- **Forward**：转发时触发。报文经过 IP 路由后，如果确定不是发往本机的，将会触发此 hook，一般用于处理转发到其他机器的数据包。
  
- **Output**：发送报文时触发。从本机程序发出的数据包，在经过 IP 路由前，将会触发此 hook，一般用于加工本地进程的输出数据包。
  
- **PostRouting**：路由后触发。从本机网卡出去的数据包，无论是本机的程序所发出的，还是由本机转发给其他机器的，都会触发此hook，一般用于源网络地址转换（Source NAT，SNAT）。

Netfilter 允许在同一个 hook 处注册多个回调函数，在注册回调函数时必须提供明确的优先级，多个回调函数就像挂在同一个 hook 上的一串链条，触发时按照优先级从高到低进行激活，因此钩子触发的回调函数集合就被称为“回调链”（Chained Callback)。

Linux 系统提供的许多网络能力，如数据包过滤、封包处理（设置标志位、修改 TTL等）、地址伪装、网络地址转换、透明代理、访问控制、[基于协议类型的连接跟踪(conntrack)](https://arthurchiao.art/blog/conntrack-design-and-implementation-zh/#1-%E5%BC%95%E8%A8%80)，带宽限速，等等，都是在 Netfilter 基础之上实现，比如 XTables 系列工具， iptables ，ip6tables 等都是基于 Netfilter 实现的。

### iptables

[iptables](https://en.wikipedia.org/wiki/Iptables#:~:text=iptables%20allows%20the%20system%20administrator,traversing%20the%20rules%20in%20chains) 是 Linux 自带的防火墙，但更像是一个强大的网络过滤工具，它在 netfilter 的基础上对回调函数的注册做了更进一步的封装，使我们无需编码，仅通过配置 iptables 规则就可以使用其功能。

iptables 内置了 5 张规则表如下：

- **raw 表**：用于去除数据包上的[连接追踪机制](https://en.wikipedia.org/wiki/Netfilter#Connection_tracking)（Connection Tracking）。

- **mangle 表**：用于修改数据包的报文头信息，如服务类型（Type Of Service，ToS）、生存周期（Time to Live，TTL）以及为数据包设置 Mark 标记，典型的应用是链路的服务质量管理（Quality Of Service，QoS）。
  
- **nat 表**：用于修改数据包的源或者目的地址等信息，典型的应用是网络地址转换（Network Address Translation），可以分为 SNAT（修改源地址） 和 DNAT（修改目的地址） 两类。
  
- **filter 表**：用于对数据包进行过滤，控制到达某条链上的数据包是继续放行、直接丢弃或拒绝（ACCEPT、DROP、REJECT），典型的应用是防火墙。
  
- **security 表**：用于在数据包上应用SELinux，这张表并不常用。

上面5个表的优先级是 raw→mangle→nat→filter→security。在新增规则时，需要指定要存入到哪张表中，如果没有指定，默认将会存入 filter 表。另外每个表能使用的链也不同，其关系如图所示：

| Tables\Chains    | PREROUTING | INPUT | FORWARD | OUTPUT | POSTROUTING |
| ---------------- | ---------- | ----- | ------- | ------ | ----------- |
| raw              | ✅          | ❌     | ❌       | ✅      | ❌           |
| mangle           | ✅          | ✅     | ✅       | ✅      | ✅           |
| nat(source)      | ❌          | ✅     | ❌       | ❌      | ✅           |
| nat(destination) | ✅          | ❌     | ❌       | ✅      | ❌           |
| filter           | ❌          | ✅     | ✅       | ✅      | ❌           |
| security         | ❌          | ✅     | ✅       | ✅      | ❌           |


Tables 里列有由上到下代表的 table 的执行顺序，由此我们可以得出处理网络包时，iptables 规则执行顺序：

- **发送到本机的包：** `PREROUTING(raw, mangle, dnat) -> INPUT(mangle, filter, security, snat)`
- **本机路由到其他机器的包：** `PREROUTING(raw, mangle, dnat) -> FORWARD(mangle, filter, security) -> POSTROUTING(mangle, snat)`
- **本地发送到其他机器的包：** `OUTPUT(raw, mangle, dnat, filter, security) -> POSTROUTING（mangle, snat）`

整体流程如图所示：
![数据包经过 Netfilter 各条链和 iptables 规则表的顺序](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/iptables-002.png)

图片来自 [Netfilter packet flow](https://commons.wikimedia.org/wiki/File:Netfilter-packet-flow.svg)

在 Linux 中，kube-proxy 可以通过配置 iptables 规则实现从 Service 到 Pod 的请求转发，后面我们会结合具体的规则看一下这个过程。

### IPSet

[IPSet](https://www.netfilter.org/projects/ipset/index.html) 是 Linux 内核提供的 iptables 配套工具，其允许通过 ipset 命令设置一系列的 IP 集合，并针对该集合设置一条 iptables 规则，从而解决了 iptables 规则过多的问题。这样可以带来如下的一些好处：

- 存储多个 IP 和端口，然后只创建一条 iptables 规则就可以实现过滤、转发，维护方便。
  
- IP 变动时可以动态修改 IPSet 集合，无需修改 iptables 规则，提升更新效率。
  
- 进行规则匹配时，时间复杂度由 O(N) 降为 O(1)。


### 网络虚拟化

#### 虚拟网卡：veth

Linux 内核支持两种虚拟网络设备的方案 [TUN/TAP](https://en.wikipedia.org/wiki/TUN/TAP) 和 [Veth(Virtual Ethernet，虚拟以太网)](https://man7.org/linux/man-pages/man4/veth.4.html)，容器主要是基于 Veth 设备实现网络通信的，因此我们这里只对 Veth 做简单介绍。

使用过网线的同学应该体验过，当我们电脑要联网时，需要将网线的一头插到电脑，另一头插到网孔上。veth 又称为虚拟以太网对（Virtual Ethernet Pair），它就像一根网线一样有两个头，从一个头进来的数据包会直接从另一个头出去。

比如两个容器分别使用了不同的网络 namespace，我们就可以将 veth 的两端分别放到这两个 namespace 中，实现两个容器间的通信。

#### 虚拟交换机：bridge

在物理机网络环境中，如果物理机器较多，每台机器都要单独配置网络的话，管理起来会非常的麻烦，因此引入了交换机，通过交换机将同一网络内的物理机连接起来，实现互相通信。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/250827-network-switch.png)

到了虚拟环境，如果容器较多，需要配置的 veth 对的数量也会急剧增加，因此为了方便管理，自然而然我们也需要一个类似交换机的角色。Linux 2.2 版本就引入了名为 Linux Bridge 的虚拟设备充当二层转发设备，工作机制和物理交换机基本一致。当数据进入 Linux Bridge 时，其根据二层 Frame 的帧类型和目的 MAC 地址做相应处理：

- 如果是广播帧：转发给所有接入网桥的设备。
- 如果是单播帧：查找地址转发表（Forwarding Database），找到目标设备。
  - 如果目标设备存在，转发到目标设备。
  - 如果目标设备不存在，则洪泛（flood）到所有接入网桥的设备，将响应信息加到自己的地址转发表中。

Linux 最初提供了 `brctl` 命令来管理 Linux Bridge，但很多新发行版里 brctl 已被淘汰，更推荐用 iproute2 工具（内置，不需要额外安装）来管理，下面是命令示例，后面介绍容器网络通信时还会看到更多操作 veth 和 bridge 的命令。

```
# 添加网桥
$ sudo ip link add name br0 type bridge

# 查看网桥
$ sudo ip link show type bridge
3: docker0: <NO-CARRIER,BROADCAST,MULTICAST,UP> mtu 1500 qdisc noqueue state DOWN mode DEFAULT group default
    link/ether ce:42:63:b6:d8:9c brd ff:ff:ff:ff:ff:ff

10: br0: <BROADCAST,MULTICAST> mtu 1500 qdisc noop state DOWN mode DEFAULT group default qlen 1000
    link/ether 36:fd:3f:5e:f4:52 brd ff:ff:ff:ff:ff:ff
```

#### 虚拟网络通信：VXLAN

通过 veth 和 Linux Bridge，我们可以将一台主机上的几个容器连接到同一个二层网络中。如果容器分布在不同的主机上，两台主机之间又隔着路由器，就不能直接把一台主机上的以太网帧发送给另一台主机上的容器了。

我们可以在已有的 IP 网络上再构建一层虚拟网络。主机之间通信使用的底层网络称为 Underlay，建立在它之上的虚拟网络称为 Overlay。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/250829-overlay-network-CAZ55HEj.png)

在介绍 VXLAN 之前，我们先看下 VLAN（Virtual Local Area Network，虚拟局域网）。在交换机上划分 VLAN，可以把一个二层网络划分为多个广播域。比如一台机器通过 ARP 广播查询另一台机器的 MAC 地址时，广播只会在它所属的 VLAN 内传播。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/280829-vlan-communication-01.gif)
[图片来源](https://trac.gateworks.com/wiki/linux/vlan)

VLAN ID 占 12 位，除去保留的取值，通常有 4094 个可用的 VLAN ID。另外，跨交换机部署同一个 VLAN 时，沿途的交换机也需要有相应的配置。

[VXLAN（Virtual eXtensible Local Area Network）](https://www.rfc-editor.org/rfc/rfc7348.html) 将原始以太网帧封装在 UDP 包中，主机之间只要能够通过 IP 网络传递这些 UDP 包，就可以在两端建立一个虚拟的二层网络。其通信过程如下。

- 两台主机之间的 IP 网络互通，在两端分别创建 VTEP（VXLAN Tunnel Endpoint，VXLAN 隧道端点）。
- 发送端的 VTEP 将原始以太网帧加上 VXLAN 头，封装到 UDP 包中。
- 外层 IP 包的源地址和目的地址分别是两个 VTEP 的 IP 地址。底层网络根据外层 IP 地址进行转发。
- 接收端的 VTEP 解包后，得到原始的以太网帧，再转发给目的容器。
  
![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/250829-vxlan-001.png)

一个更详细的 VXLAN 报文格式如下：

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/250829-vxlan-002.jpg)

从左到右依次为：

- **Outer MAC Header**：MAC 头信息，主要包含宿主机 MAC 地址以及下一站的目标 MAC 地址。
- **Outer IP Header**：IP 包信息，这里主要封装的是宿主机的 IP 和目的主机的 IP 地址。
- **UDP Header**。VXLAN 的标准 UDP 目的端口为 4789，具体实现也可以使用其他端口。比如后面介绍的 Flannel 在 Linux 上默认使用 8472。
- **VXLAN Header**。其中的 VNI（VXLAN Network Identifier）占 24 位，可以区分约 1677 万个虚拟网络。
- **Origin Frame**：原始帧，由容器发出的二层帧数据包。

从上面的报文结构中可以看到，使用 IPv4 时，封装后通常会增加 50 个字节，分别是 14 个字节的以太网头、20 个字节的 IP 头、8 个字节的 UDP 头和 8 个字节的 VXLAN 头。所以当主机网卡的 MTU 为 1500 时，使用 VXLAN 的 Pod 网卡的 MTU 通常会设置为 1450，给封装预留出这 50 个字节。

## Kubernetes 网络通信

### Container To Container

同一个 Pod 中的容器共享网络 namespace，有相同的 IP 地址，也共用一套端口。比如一个 Pod 中运行了两个容器，其中一个容器中的 Nginx 监听了 80 端口，在另一个容器中就可以通过 `localhost:80` 访问 Nginx。

如果把这两个容器分别部署到两个 Pod 中，即使两个 Pod 都运行在同一台主机上，访问 `localhost:80` 也只能访问到自己所在的 Pod。下面我们先用 Docker 看下两个网络 namespace 之间的通信过程，再看下 Kubernetes 中不同节点上的 Pod 是如何通信的。

前面我们介绍了 veth 和 bridge，Docker 默认的 bridge 网络就用到了这两种设备。Docker 启动时会创建一个名为 docker0 的网桥，同一台主机上接入这个网桥的容器可以通过它互相通信。

```bash
$ ip addr
1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536 qdisc noqueue state UNKNOWN group default qlen 1000
    link/loopback 00:00:00:00:00:00 brd 00:00:00:00:00:00
    inet 127.0.0.1/8 scope host lo
       valid_lft forever preferred_lft forever
    inet6 ::1/128 scope host
       valid_lft forever preferred_lft forever
2: eth0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP group default qlen 1000
    link/ether 00:16:3e:16:3d:ab brd ff:ff:ff:ff:ff:ff
    altname enp0s5
    altname ens5
    inet 172.17.150.182/20 metric 100 brd 172.17.159.255 scope global dynamic eth0
       valid_lft 304340421sec preferred_lft 304340421sec
    inet6 fe80::216:3eff:fe16:3dab/64 scope link
       valid_lft forever preferred_lft forever
3: docker0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue state UP group default
    link/ether 02:42:7e:92:97:c9 brd ff:ff:ff:ff:ff:ff
    inet 172.18.0.1/16 brd 172.18.255.255 scope global docker0
       valid_lft forever preferred_lft forever
    inet6 fe80::42:7eff:fe92:97c9/64 scope link
       valid_lft forever preferred_lft forever
   ```

可以看到 docker0 的 IP 地址为 `172.18.0.1/16`。我们在默认的 bridge 网络下启动两个 Nginx 容器，Docker 会给每个容器分配一个 `172.18.0.0/16` 网段的地址，并通过一对 veth 设备将容器和 docker0 连接起来。

- 创建容器

```bash

$ docker run -d --name nginx1 -p 8080:80 nginx
d0cdb3f0af4fb69c558638d1480dbbbe77239b283a235077a450a1e4fadb8ffc

$ docker run -d --name nginx2 -p 8081:80 nginx
a4d7a79833a558a1dc619019b77938999557ef858ecc84b8c83844a22137fa56


$ docker ps
CONTAINER ID   IMAGE     COMMAND                  CREATED          STATUS          PORTS                                   NAMES
a4d7a79833a5   nginx     "/docker-entrypoint.…"   4 seconds ago    Up 2 seconds    0.0.0.0:8081->80/tcp, :::8081->80/tcp   nginx2
d0cdb3f0af4f   nginx     "/docker-entrypoint.…"   13 seconds ago   Up 12 seconds   0.0.0.0:8080->80/tcp, :::8080->80/tcp   nginx1

```

- 查看网络设备

```bash
$ ip link
1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536 qdisc noqueue state UNKNOWN mode DEFAULT group default qlen 1000
    link/loopback 00:00:00:00:00:00 brd 00:00:00:00:00:00
2: eth0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP mode DEFAULT group default qlen 1000
    link/ether 00:16:3e:16:3d:ab brd ff:ff:ff:ff:ff:ff
    altname enp0s5
    altname ens5
3: docker0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue state UP mode DEFAULT group default
    link/ether 02:42:7e:92:97:c9 brd ff:ff:ff:ff:ff:ff
30: vetha9d0324@if29: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue master docker0 state UP mode DEFAULT group default
    link/ether ba:0f:72:b2:48:12 brd ff:ff:ff:ff:ff:ff link-netnsid 0
32: veth11ff0d5@if31: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue master docker0 state UP mode DEFAULT group default
    link/ether 3a:2c:d0:46:01:24 brd ff:ff:ff:ff:ff:ff link-netnsid 1

$ ip link show master docker0
30: vetha9d0324@if29: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue master docker0 state UP mode DEFAULT group default
    link/ether ba:0f:72:b2:48:12 brd ff:ff:ff:ff:ff:ff link-netnsid 0
32: veth11ff0d5@if31: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue master docker0 state UP mode DEFAULT group default
    link/ether 3a:2c:d0:46:01:24 brd ff:ff:ff:ff:ff:ff link-netnsid 1
```

可以看到多了 `30: vetha9d0324@if29` 和 `32: veth11ff0d5@if31` 两个 veth 设备，并且都连到了 docker0 网桥。以第一个为例，其意思是编号为 30 的 veth 设备，与之配对的是 `@if29`，即编号为 29 的 veth，而这个设备应该是在容器内部的，我们进入对应容器查看一下。

```bash
$ docker run -it --net container:d0cdb3f0af4f nicolaka/netshoot
                    dP            dP                           dP
                    88            88                           88
88d888b. .d8888b. d8888P .d8888b. 88d888b. .d8888b. .d8888b. d8888P
88'  `88 88ooood8   88   Y8ooooo. 88'  `88 88'  `88 88'  `88   88
88    88 88.  ...   88         88 88    88 88.  .88 88.  .88   88
dP    dP `88888P'   dP   `88888P' dP    dP `88888P' `88888P'   dP

Welcome to Netshoot! (github.com/nicolaka/netshoot)
Version: 0.13


d0cdb3f0af4f  ~  ip addr
1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536 qdisc noqueue state UNKNOWN group default qlen 1000
    link/loopback 00:00:00:00:00:00 brd 00:00:00:00:00:00
    inet 127.0.0.1/8 scope host lo
       valid_lft forever preferred_lft forever
29: eth0@if30: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue state UP group default
    link/ether 02:42:ac:12:00:02 brd ff:ff:ff:ff:ff:ff link-netnsid 0
    inet 172.18.0.2/16 brd 172.18.255.255 scope global eth0
       valid_lft forever preferred_lft forever

 d0cdb3f0af4f  ~  cat /sys/class/net/eth0/iflink
30

```

可以看到容器内部的 eth0 设备为 `29: eth0@if30`，其编号为 29，关联的设备编号是 30。此时整个网络结构如图：

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/container-network.png)

下面我们看下第一个容器中的路由表。

```
d0cdb3f0af4f  ~  route -n
Kernel IP routing table
Destination     Gateway         Genmask         Flags Metric Ref    Use Iface
0.0.0.0         172.18.0.1      0.0.0.0         UG    0      0        0 eth0
172.18.0.0      0.0.0.0         255.255.0.0     U     0      0        0 eth0
```

访问同一网段 `172.18.0.0/16` 的另一个容器时，数据包通过 eth0 发出，经由与它配对的 veth 设备到达 docker0 网桥，再由网桥根据目的 MAC 地址转发给对应的容器。

我们再看下主机的路由表。

```
$ route -n
Kernel IP routing table
Destination     Gateway         Genmask         Flags Metric Ref    Use Iface
0.0.0.0         172.17.159.253  0.0.0.0         UG    100    0        0 eth0
100.100.2.136   172.17.159.253  255.255.255.255 UGH   100    0        0 eth0
100.100.2.138   172.17.159.253  255.255.255.255 UGH   100    0        0 eth0
172.17.144.0    0.0.0.0         255.255.240.0   U     100    0        0 eth0
172.17.159.253  0.0.0.0         255.255.255.255 UH    100    0        0 eth0
172.18.0.0      0.0.0.0         255.255.0.0     U     0      0        0 docker0
```
可以看到请求 ``172.18.0.0/16`` 网段的都会路由至 docker0 设备，最终发送到某个容器，因此我们在主机访问刚创建的 NGINX 容器是可以访问成功的。

```
$ curl 172.18.0.2
<!DOCTYPE html>
<html>
<head>
<title>Welcome to nginx!</title>
<style>
. . .
```

容器的网络 namespace 是互相隔离的，上述容器创建的过程基本可以概括为：

- 创建 namespace
- 创建 veth 对并设置地址
- 将 veth 对一头连到容器的 namespace，一头连到docker0
- 启动 veth 设备，初始化路由表

我们完全可以通过命令行模拟上述操作，实现两个网络 namespace 的互通，步骤如下：

**1. 创建 namespace**

```bash
$ sudo ip netns add test1
$ sudo ip netns add test2
```

**2. 创建 veth 对**

```bash
$ sudo ip link add veth-test1 type veth peer name veth-test2
```

**3. 将 veth 对加到 namespace 中**

```bash
$ sudo ip link set veth-test1 netns test1
$ sudo ip link set veth-test2 netns test2
```

**4. 给 veth 添加地址**

```bash
$ sudo ip netns exec test1 ip addr add 192.168.1.1/24 dev veth-test1
$ sudo ip netns exec test2 ip addr add 192.168.1.2/24 dev veth-test2
```

**5. 启动 veth 设备**

```bash
$ sudo ip netns exec test1 ip link set dev veth-test1 up
$ sudo ip netns exec test2 ip link set dev veth-test2 up
```

**6. 在 test1 namespace 中访问 test2**

```bash
$ sudo ip netns exec test1 ping 192.168.1.2
PING 192.168.1.2 (192.168.1.2) 56(84) bytes of data.
64 bytes from 192.168.1.2: icmp_seq=1 ttl=64 time=0.060 ms
64 bytes from 192.168.1.2: icmp_seq=2 ttl=64 time=0.053 ms
64 bytes from 192.168.1.2: icmp_seq=3 ttl=64 time=0.038 ms
```

### CNI 规范

前面的例子中，我们创建了网络 namespace 和 veth 设备，又给网卡分配了 IP 地址。Kubernetes 在创建 Pod 时，也需要做类似的工作。

[CNI（Container Network Interface）](https://www.cni.dev/docs/spec/) 规定了容器运行时调用网络插件的方式。比如添加网络时，容器运行时会将网络 namespace 的路径、网卡名称等信息传递给插件，由插件负责配置网络。IP 地址的分配与回收还可以交给专门的 IPAM（IP Address Management）插件来完成。

我们在节点上可以看到已经安装的 CNI 插件。

```
$ ls /opt/cni/bin/
bandwidth  calico       dhcp   firewall  host-device  ipvlan    macvlan  ptp  static  tuning  vrf
bridge     calico-ipam  dummy  flannel   host-local   loopback  portmap  sbr  tap     vlan
```

以 Flannel 为例，在 `/etc/cni/net.d/` 目录下可以看到如下配置。

```json
{
  "cniVersion": "0.3.1",
  "name": "container-cni-list",
  "plugins": [
    {
      "type": "flannel",
      "delegate": {
        "isDefaultGateway": true,
        "hairpinMode": true,
        "ipMasq": true,
        "kubeconfig": "/etc/cni/net.d/flannel-kubeconfig"
      }
    }
  ]
}
```

创建一个普通的 Pod 时，kubelet 通过 CRI 调用容器运行时创建 Pod Sandbox。容器运行时准备好网络 namespace 后，按照上面的配置调用 flannel 插件，执行 `ADD` 操作。

flannel 插件根据本节点分配到的子网生成配置，再调用 bridge 插件将 Pod 接入网桥，默认由 host-local 插件分配 IP 地址。网络配置完成后，容器运行时就可以将 Pod 的 IP 地址等信息返回给 kubelet。同一个 Pod 中的业务容器都使用这个网络 namespace。删除 Pod、清理网络时，容器运行时会调用插件执行 `DEL` 操作，释放相应的资源。

下面是一些常用的 CNI 插件。

![常用的 CNI 插件](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/k8s-network-02.png)

### 跨主机的网络通信

同一台主机上的两个 Pod 可以通过网桥互相通信，也可以由主机直接路由转发。两个 Pod 分别部署在两台主机上时，主机之间的网络通常只知道主机的 IP 地址，给 Pod 分配的地址在这个网络中未必能路由。

比如我们在使用 Flannel 的集群中部署了 3 个 Nginx Pod，分别运行在 3 个节点上。将节点和 Pod 的 IP 地址整理如下。

| 节点 | 节点 IP | Pod 所在网段 | Pod IP |
| --- | --- | --- | --- |
| node1 | 172.19.0.8 | 10.233.64.0/24 | 10.233.64.4 |
| node2 | 172.19.0.13 | 10.233.65.0/24 | 10.233.65.3 |
| node3 | 172.19.0.15 | 10.233.66.0/24 | 10.233.66.2 |

node1 能访问 node2 的 `172.19.0.13`，并不表示它知道发往 `10.233.65.3` 的数据包应该交给 node2。常见的处理方式有两种。

- **直接路由**。给 node1 添加一条路由，访问 `10.233.65.0/24` 网段时，下一跳为 `172.19.0.13`。如果中间还要经过其他路由器，这些路由器也需要知道如何到达相应的 Pod 网段。
- **Overlay 网络**。在原有的数据包外面再封装一层，外层 IP 包的目的地址为 `172.19.0.13`。底层网络（Underlay）把包送到 node2 后，由 node2 解包，再交给 `10.233.65.3`。

### Pod To Pod

下面我们就以 `10.233.64.4` 访问 `10.233.65.3` 为例，看下 Flannel 和 Calico 分别是如何实现跨主机通信的。

#### Flannel VXLAN

使用 [Flannel](https://github.com/flannel-io/flannel) 时，每个节点分配到一个子网。各个节点上都运行着 flanneld，它可以获取到其他节点的子网以及节点 IP 等信息。

Flannel 早期的 UDP 模式由用户空间的 flanneld 读写 TUN 设备，负责数据包的封装和解封装。现在常用的 [VXLAN 模式](https://github.com/flannel-io/flannel/blob/master/Documentation/backends.md)由 flanneld 维护路由表、邻居表和转发表，数据包的封装和解封装在内核中完成。

在 node1 上查看 VXLAN 设备和路由表，摘取其中几行。

```bash
$ ip -d addr show type vxlan
11: flannel.1: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 8450 qdisc noqueue state UNKNOWN group default
    vxlan id 1 local 172.19.0.8 dev eth0 srcport 0 0 dstport 8472 nolearning
    inet 10.233.64.0/32 scope global flannel.1

$ ip route
10.233.64.0/24 dev cni0 proto kernel scope link src 10.233.64.1
10.233.65.0/24 via 10.233.65.0 dev flannel.1 onlink
10.233.66.0/24 via 10.233.66.0 dev flannel.1 onlink
```

可以看到访问本机的 Pod 走 cni0 网桥，访问 node2 上的 Pod 走 flannel.1 设备。这里的 `10.233.65.0` 是 node2 上 flannel.1 设备的 IP 地址。另外，flannel.1 的 MTU 为 8450，是因为这台主机网卡的 MTU 为 8500，同样给封装预留了 50 个字节。

1. 数据包从 Pod 的 eth0 经 veth 和 cni0 到达 node1。node1 查找路由表，将发往 `10.233.65.3` 的数据包交给 flannel.1。
2. node1 根据邻居表找到对端 flannel.1 的 MAC 地址，再根据 VXLAN 转发表找到对端节点的 IP 地址 `172.19.0.13`，封装后通过主机的 eth0 发出。
3. node2 收到 UDP 包后，由 VXLAN 设备解包，再经本机路由和 cni0 网桥将数据包交给目的 Pod。

我们用 tcpdump 抓包后，用 Wireshark 打开看下 UDP 包中 VXLAN 的信息。

![Flannel VXLAN 抓包，外层是节点 IP，内层是 Pod IP](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/flannel-vxlan-wireshark.png)

外层 IP 包的目的地址为 `172.19.0.13`，UDP 目的端口为 8472，VNI 为 1，和上面 flannel.1 的配置一致。展开 VXLAN 报文可以看到，里面 IP 包的目的地址仍然是 `10.233.65.3`。

#### Flannel host-gw

将 Flannel 的后端改为 `host-gw` 后，再看下 node1 的路由表。

```bash
$ ip -d route
unicast 10.233.64.0/24 dev cni0 proto kernel scope link src 10.233.64.1
unicast 10.233.65.0/24 via 172.19.0.13 dev eth0 proto boot scope global
unicast 10.233.66.0/24 via 172.19.0.15 dev eth0 proto boot scope global
```

同样是访问 `10.233.65.0/24` 网段，这次的下一跳变成了 node2 的 IP 地址 `172.19.0.13`，数据包直接通过主机的 eth0 发出。

![Flannel 使用 VXLAN 和 host-gw 时，node1 发往 node2 的数据包](./images/flannel-path.svg)

node1 通过 ARP 获取的是 `172.19.0.13` 对应的 MAC 地址，发送的以太网帧的目的 MAC 地址是 node2 网卡的 MAC 地址，而 IP 包的目的地址还是 `10.233.65.3`。node2 收到后查找本机路由表，就可以把数据包转发给对应的 Pod。

host-gw 省去了封包、解包的过程，代价是两个节点需要二层互通。

#### Calico BGP 模式

在 host-gw 的例子中，flanneld 根据各节点分配到的子网，在本机添加了到其他节点的路由。[Calico](https://docs.tigera.io/calico/latest/reference/architecture/overview) 也可以通过路由实现 Pod 之间的通信。下面我们以 Linux 上使用 BGP（Border Gateway Protocol，边界网关协议）交换路由、数据包不做封装的情况为例。

为了方便比较，我们沿用上面两个 Pod 的 IP 地址。Calico IPAM 默认以 [64 个 IPv4 地址为一组](https://docs.tigera.io/calico/latest/networking/ipam/change-block-size)给节点分配地址块。假设 node2 分配到的地址块为 `10.233.65.0/26`，其中的 `10.233.65.3` 分配给了 Nginx Pod。

- 创建 Pod 时，Calico 的 CNI 插件为 Pod 创建一对 veth 设备，一端放到 Pod 中，另一端留在主机上。我们在主机上看到的名称以 `cali` 开头的网卡，就是 veth 在主机上的一端。
- node2 上的 Felix 负责维护到本机 Pod 的路由和网络策略。访问 `10.233.65.3` 时，通过对应的 cali 网卡就可以把数据包送给 Pod，中间无需再接一个 cni0 网桥。
- node2 上的 BGP 客户端 BIRD 将本节点负责的网段通告给 node1。node1 学习到这条路由后，就知道访问 `10.233.65.0/26` 网段的下一跳是 `172.19.0.13`。

![node2 通过 BGP 向 node1 通告路由，node1 根据路由将数据包转发给 node2 上的 Pod](./images/calico-bgp.svg)

图中两条箭头的方向刚好相反。node2 告诉 node1 哪些地址可以经由它访问，实际通信时数据包由 node1 发往 node2。路由建立后，[数据包由 Linux 内核转发](https://docs.tigera.io/calico/latest/reference/architecture/data-path)，不需要每次通信都向 BIRD 查询路由。

节点比较少时，各个节点之间可以两两建立 BGP 连接。假设有 100 个节点，就需要建立 `100 × 99 / 2 = 4950` 个连接。节点较多时，可以使用 [Route Reflector](https://docs.tigera.io/calico/latest/networking/configuring/bgp) 转发路由信息，Pod 之间的流量仍然可以直接在两个节点之间传递。

#### Calico IPIP 与 VXLAN

上面的例子中，两个节点在同一个子网内。如果两个节点分别位于不同的子网，中间的路由器又没有到 Pod 网段的路由，直接发送目的地址为 `10.233.65.3` 的 IP 包，路由器就不知道该往哪里转发了。

这种情况下，可以让底层网络只负责转发两个节点之间的数据包。Calico 支持 [IPIP 和 VXLAN](https://docs.tigera.io/calico/latest/networking/configuring/vxlan-ipip) 两种封装方式。

- **IPIP**（IP in IP）直接在原始 IP 包外面再加一个 IP 头。发送端的主机将数据包交给 `tunl0` 设备封装，接收端的主机解包后，根据内层 IP 包的目的地址将其转发给 Pod。
- **VXLAN** 和前面介绍的 Flannel VXLAN 原理一样，将以太网帧封装到 UDP 包中，Calico 在 Linux 上使用的 VXLAN 设备通常叫 `vxlan.calico`。

![同一个 Pod 的 IP 包直接发送、采用 IPIP 和 VXLAN 封装时的报文结构](./images/calico-encapsulation.svg)

**BGP 解决的是路由信息如何传递的问题，IPIP 和 VXLAN 解决的是数据包如何封装的问题。** 比如使用 IPIP 时，Calico 默认仍通过 BGP 分发路由。使用 VXLAN 时，默认由 Felix 根据集群中的节点和地址分配信息设置路由，可以不使用 BGP。

如果只希望跨子网通信时封装数据包，可以配置 `CrossSubnet`。比如上面 node1 和 node2 都在 `172.19.0.0/20` 网段内，两个节点之间就可以直接路由转发，访问其他子网中节点上的 Pod 时才需要封装。

和 Flannel 的 host-gw 相比，使用 BGP 时还可以将 Pod 网段的路由通告给支持 BGP 的路由器。这样即使两个节点不在同一个子网中，只要沿途的路由器都能正确转发 Pod 的数据包，也可以省去隧道封装。

除了提供 Pod 之间的网络通信，Calico 还可以根据 [NetworkPolicy](./security.md#_8-network-policy) 限制哪些 Pod 可以互相访问。这部分我们在安全机制一篇中介绍。

### Service To Pod

#### Service 简介

前面我们直接使用 Pod 的 IP 地址访问 Nginx。如果删除其中一个 Pod，Deployment 会重新创建一个 Pod，新创建的 Pod 可能被调度到其他节点上，IP 地址也会随之变化。

Kubernetes 通过 [Service](https://kubernetes.io/zh-cn/docs/concepts/services-networking/service/) 给这组 Pod 提供一个固定的访问入口。我们在创建 Nginx Deployment 的同时，给它创建一个名为 `nginx-service` 的 Service。

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: nginx-deployment
  labels:
    app: nginx
spec:
  replicas: 3  # 创建 3 个 Pod
  selector:
    matchLabels:
      app: nginx
  template:
    metadata:
      labels:
        app: nginx
    spec:
      containers:
      - name: nginx
        image: nginx:latest
        ports:
        - containerPort: 80
---
apiVersion: v1
kind: Service
metadata:
  name: nginx-service
  labels:
    app: nginx
spec:
  type: ClusterIP  # 服务类型为 ClusterIP
  selector:
    app: nginx
  ports:
  - protocol: TCP
    port: 80          # Service 的端口
    targetPort: 80    # Pod 内容器的端口
```

Service 通过 `selector` 选择同一命名空间下标签为 `app: nginx` 的 Pod。我们看下创建的 Service 以及它对应的后端地址。

```bash
$ kubectl get svc nginx-service
NAME            TYPE        CLUSTER-IP     EXTERNAL-IP   PORT(S)   AGE
nginx-service   ClusterIP   10.233.40.88   <none>        80/TCP    98s

$ kubectl get endpointslices -l kubernetes.io/service-name=nginx-service -o yaml
```

[EndpointSlice](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/) 中记录了后端的 IP 地址、端口以及就绪状态等信息。以上面的 3 个 Pod 为例，摘取其中的一部分，内容如下。

```yaml
ports:
- port: 80
  protocol: TCP
endpoints:
- addresses: ["10.233.64.4"]
  conditions:
    ready: true
- addresses: ["10.233.65.3"]
  conditions:
    ready: true
- addresses: ["10.233.66.2"]
  conditions:
    ready: true
```

如果 node2 上的 Pod 就绪探针检查失败，对应的地址还可以保留在 EndpointSlice 中，只是 `ready` 变成了 `false`。等节点上的转发规则更新后，新的连接就会转发给另外两个就绪的 Pod。这期间应用程序访问的地址一直是 `10.233.40.88:80`。

早期 Kubernetes 使用一个 Endpoints 对象记录一个 Service 所有的后端地址。比如一个 Service 有 3000 个后端，其中一个 Pod 的 IP 地址发生变化，也需要更新整个对象。使用 EndpointSlice 后，默认每个对象最多记录 100 个后端，只需要更新涉及的那部分对象。原来的 [Endpoints API](https://kubernetes.io/blog/2025/04/24/endpoints-deprecation/) 从 Kubernetes 1.33 开始被弃用。

Service 也可以不设置 `selector`。比如我们将 Elasticsearch 部署在集群外的几台主机上，希望集群内的应用程序也能通过 Service 访问它，就可以自己维护相应的 EndpointSlice，通过 `kubernetes.io/service-name` 标签将它和同一命名空间内的 Service 关联起来。

```yaml
apiVersion: v1
kind: Service
metadata:
  name: elasticsearch
spec:
  ports:
  - name: http
    port: 9200
---
apiVersion: discovery.k8s.io/v1
kind: EndpointSlice
metadata:
  name: elasticsearch-1
  labels:
    kubernetes.io/service-name: elasticsearch
    endpointslice.kubernetes.io/managed-by: manual
addressType: IPv4
ports:
- name: http
  protocol: TCP
  port: 9200
endpoints:
- addresses: ["192.168.24.14"]
- addresses: ["192.168.24.15"]
```

#### Service 分类

Service 的 `spec.type` 有下面 4 种取值。

- **ClusterIP**。默认类型，Kubernetes 给 Service 分配一个集群内使用的虚拟 IP，前面的 `nginx-service` 就是这种类型。
- **NodePort**。除了可以通过 ClusterIP 访问外，还可以通过节点的 IP 地址和分配的端口访问 Service。默认的端口分配范围为 30000～32767。
- **LoadBalancer**。由云厂商或 [MetalLB](https://metallb.io/) 等实现提供负载均衡器，集群外部的客户端可以通过负载均衡器对外提供的地址访问 Service。
- **ExternalName**。给已有的域名起一个别名。比如将 `db-service` 映射到云数据库的域名，DNS 查询会返回一条 CNAME 记录，客户端解析出地址后直接连接数据库，Kubernetes 不参与这次连接的转发。

我们以 NodePort 为例，看下 Service 中几个端口的区别。

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx-nodeport
spec:
  type: NodePort
  selector:
    app: nginx
  ports:
    - protocol: TCP
      port: 8080
      targetPort: 80
      nodePort: 30036
```

在集群外可以通过 `172.19.0.8:30036` 访问这个 Service，在集群内还可以通过它的 ClusterIP 和 8080 端口访问。两种方式最终访问的都是 Nginx 在 Pod 中监听的 80 端口。这里的 30036、8080 和 80 分别对应 `nodePort`、`port` 和 `targetPort`。

还有一种常用的 Service 叫 Headless Service。它的 `type` 仍然是 `ClusterIP`，只是将 `clusterIP` 设置为 `None`，Kubernetes 就不会给它分配虚拟 IP。我们在下面介绍 DNS 时再看它的用法。

#### kube-proxy 实现原理

以 Linux 上的 [kube-proxy](https://kubernetes.io/docs/reference/networking/virtual-ips/) 为例，每个节点上的 kube-proxy 都会监听 Service 和 EndpointSlice 的变化，更新本机的转发规则。早期的 userspace 模式会由 kube-proxy 在用户空间代理连接，后来使用的 iptables、IPVS 和 nftables 模式都由内核转发数据包。

##### iptables 模式

假设 node1 上的一个 Pod 访问 `10.233.40.88:80`，这次选中的是 node2 上的 `10.233.65.3:80`。我们结合前面介绍的 Netfilter，看下目的地址是在哪一步发生变化的。

![节点上的 iptables 为新连接选择后端，DNAT 将 Service 地址转换成选中的 Pod 地址](./images/service-dnat.svg)

从普通 Pod 发出的数据包经 veth 进入宿主机，经过宿主机的 PREROUTING 链。如果在宿主机上直接执行 `curl http://10.233.40.88`，数据包由本机进程发出，经过 OUTPUT 链。查看 nat 表可以看到，两条链上都有跳转到 KUBE-SERVICES 的规则。

```bash
$ sudo iptables -t nat -S PREROUTING
-A PREROUTING -m comment --comment "kubernetes service portals" -j KUBE-SERVICES

$ sudo iptables -t nat -S OUTPUT
-A OUTPUT -m comment --comment "kubernetes service portals" -j KUBE-SERVICES
```

我们再看下和 `nginx-service` 有关的几条规则。为了方便阅读，这里省略了计数器、注释等信息。

```text
KUBE-SERVICES
  10.233.40.88:80  → KUBE-SVC-V2OKYYMBY3REGZOG

KUBE-SVC-V2OKYYMBY3REGZOG
  probability 0.33333333349  → KUBE-SEP-FOSYNTRPSERVNODE
  probability 0.50000000000  → KUBE-SEP-2H4DDHMGXF2HFD2H
                             → KUBE-SEP-76F2POANROK2TCTZ

KUBE-SEP-2H4DDHMGXF2HFD2H
  DNAT  → 10.233.65.3:80
```

KUBE-SERVICES 根据目的 IP、协议和端口，找到这个 Service 对应的 KUBE-SVC 链。KUBE-SVC 链中的 3 条规则分别对应 3 个 Pod。

这里第一条规则的匹配概率是 1/3，第二条是 1/2，第三条没有设置概率。因为只有第一条规则没有匹配上时才会匹配第二条，所以选中第二个 Pod 的概率是 `2/3 × 1/2 = 1/3`。剩下的连接匹配第三条规则，3 个 Pod 被选中的概率也就相同了。

假设匹配到第二条规则，数据包会进入 `KUBE-SEP-2H4DDHMGXF2HFD2H` 链，通过 DNAT 将目的地址由 `10.233.40.88:80` 改为 `10.233.65.3:80`。接下来就是前面介绍的 Pod 之间的通信过程了。

Linux 通过 conntrack 记录这次地址转换，响应包返回时会做相反的转换。对客户端来说，它连接的仍是 `10.233.40.88:80`。如果我们使用 HTTP 长连接，同一条 TCP 连接上的多次请求都会到达同一个 Pod。只有新建连接时才会重新选择后端。

有些场景还需要做源地址转换。比如在这个集群中，kube-proxy 给源地址不属于 Pod 网段 `10.233.64.0/18`、访问这个 ClusterIP 的包打上标记，随后在 POSTROUTING 链上通过 MASQUERADE 将请求的源地址改为出口网卡的 IP 地址。这样响应包就会经由做地址转换的节点返回。

##### IPVS 模式

上面我们在 KUBE-SERVICES 链中看到，每个 Service 的 IP 和端口都有相应的匹配规则。随着 Service 数量的增加，顺序匹配的规则也越来越多。IPVS 使用哈希表查找虚拟服务，再根据调度算法选择后端。

在 IPVS 模式下，kube-proxy 会将 ClusterIP 绑定到 `kube-ipvs0` 虚拟网卡上，通过 IPVS 配置虚拟服务和后端地址，同时还会用到 IPSet 和 iptables 处理端口匹配、地址转换等工作。

下面是原来使用 IPVS 模式时执行 `ipvsadm -Ln` 看到的部分信息。

```bash
$ sudo ipvsadm -Ln
Prot LocalAddress:Port Scheduler Flags
  -> RemoteAddress:Port           Forward Weight ActiveConn InActConn
TCP  10.233.29.12:80 rr
  -> 10.233.71.2:80               Masq    1      0          0
  -> 10.233.75.2:80               Masq    1      0          0
  -> 10.233.102.131:80            Masq    1      0          0
```

可以看到 `10.233.29.12:80` 对应 3 个后端，调度算法是 `rr`（Round Robin），即轮流将新连接分配给这 3 个 Pod。

##### nftables 模式

nftables 也使用 Linux 内核的 Netfilter。比如我们可以将协议、目的 IP 和端口作为一个组合，在映射表中直接查找对应的 Service 规则，省去逐条匹配的过程。某个 Service 的后端发生变化时，也只需要更新相应的规则。

[nftables 模式](https://kubernetes.io/docs/reference/networking/virtual-ips/#nftables-proxy-mode)在 Kubernetes 1.33 中已进入稳定阶段，需要 Linux 5.13 或以上版本的内核。IPVS 模式从 Kubernetes 1.35 开始被弃用，并[计划在 1.40 版本移除](https://kubernetes.io/blog/2026/11/16/ipvs-removal/)。

### <span id="dns-for-service">DNS 与服务发现</span>

前面我们在访问 Nginx 时使用的是 `10.233.40.88:80`。实际上，在同一个命名空间下的另外一个 Pod 中，我们直接执行 `curl http://nginx-service` 就可以访问 Nginx。

#### Pod 中的域名解析

我们进入 default 命名空间下的一个 Pod，看下它的 DNS 配置。假设集群使用的域名为 `cluster.local`，DNS 服务的 ClusterIP 为 `10.233.0.3`。

```bash
$ cat /etc/resolv.conf
nameserver 10.233.0.3
search default.svc.cluster.local svc.cluster.local cluster.local
options ndots:5
```

这部分配置由 kubelet 根据 Pod 的 DNS 策略等信息生成，通过容器运行时提供给 Pod。上面是使用默认的 `ClusterFirst` 策略时常见的配置。

- `nameserver` 指定 DNS 服务器的地址。
- `search` 指定解析域名时可以依次补上的后缀。
- `ndots:5` 表示对于没有以点结尾的域名，如果其中的点少于 5 个，解析器通常会先尝试加上 `search` 中的后缀，否则优先按原域名查询。

比如访问 `nginx-service` 时，解析器先尝试查询 `nginx-service.default.svc.cluster.local`，查到对应的 IP 地址后就不用再往下找了。

如果应用程序部署在 test 命名空间下，`search` 中的第一项就变成了 `test.svc.cluster.local`。这时我们可以用 `nginx-service.default` 访问 default 下的服务。加上第二个后缀 `svc.cluster.local` 后，得到的还是上面的域名。

![Pod 查询 nginx-service，CoreDNS 返回 ClusterIP，客户端再访问 Nginx](./images/service-dns.svg)

Kubernetes 中常用 [CoreDNS](https://coredns.io/plugins/kubernetes/) 提供域名解析服务。CoreDNS 的 kubernetes 插件通过 API Server 监听 Service、EndpointSlice 等资源的变化，在本地维护域名解析所需要的信息。查询到 Service 的 IP 地址后，应用程序会向 `10.233.40.88:80` 发起连接，后面的请求转发过程我们在上一节已经介绍过了。

#### 普通 Service 与 Headless Service

我们给前面 3 个 Nginx Pod 再创建一个 Headless Service，使用相同的标签选择器。

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nginx-headless
spec:
  clusterIP: None
  selector:
    app: nginx
  ports:
  - port: 80
```

在安装了 dig 的容器中分别查询这两个 Service 的 A 记录，结果如下。

```bash
$ dig +short nginx-service.default.svc.cluster.local.
10.233.40.88

$ dig +short nginx-headless.default.svc.cluster.local.
10.233.64.4
10.233.65.3
10.233.66.2
```

同样是 3 个 Pod，查询普通 Service 得到的是一个 ClusterIP，查询 Headless Service 得到的则是 3 个就绪 Pod 的 IP 地址。后一种情况下，客户端自己选择一个地址建立连接，也就没有了通过 Service 的虚拟 IP 做负载均衡的过程。

如果 node2 上的 Pod 重建后 IP 地址变了，第一条命令的结果仍然是 `10.233.40.88`。等 EndpointSlice 和 DNS 记录更新、缓存过期后，第二条命令就可以查到新地址了。

前面在介绍 [StatefulSet](./controller.md#_4-statefulset) 时，我们给它配置了一个名为 `nginx` 的 Headless Service。假设 StatefulSet 的名称为 `web`，我们还可以通过 `web-1.nginx.default.svc.cluster.local` 单独访问 web-1。即使 web-1 被调度到其他节点上，重新分配了 IP 地址，访问它的域名也没变。

#### 集群外的域名解析

Pod 也经常需要访问集群外的服务。比如访问 `www.example.com`，这个域名中只有两个点，按上面的配置，解析器可能会先查询 `www.example.com.default.svc.cluster.local` 等几个域名，最后才查询 `www.example.com`。前面使用 dig 时在域名末尾加了一个点，表示给出的是完整域名，无需再补后缀。

对于集群域名以外的查询，CoreDNS 通常通过 [forward 插件](https://kubernetes.io/docs/tasks/administer-cluster/dns-custom-nameservers/)转发给上游 DNS 服务器。如果使用前面介绍的 ExternalName，查询 `db-service.default.svc.cluster.local` 得到的是一条指向云数据库域名的 CNAME 记录，还需要解析这个域名才能得到数据库的 IP 地址。

集群中 Pod 较多时，同一个域名可能会被反复查询。Kubernetes 提供了 [NodeLocal DNSCache](https://kubernetes.io/docs/tasks/administer-cluster/nodelocaldns/)，通过 DaemonSet 在每个节点上运行一个 DNS 缓存。Pod 查询集群内的域名时，命中缓存就可以直接在本机返回，未命中时再向集群中的 CoreDNS 查询。

### Ingress 与 Gateway

上面的 `nginx-service.default.svc.cluster.local` 供集群内的应用程序使用。如果要让用户在集群外通过浏览器访问我们的网站，可以将 Service 的类型设置为 LoadBalancer，再将网站的域名解析到负载均衡器的地址上。

比如我们把网站的静态文件放到 Nginx 中，另外部署了一组提供 API 的 Pod，对应的 Service 分别是 `nginx-service` 和 `api-service`。浏览器访问 `https://www.example.com/` 时，我们希望由 Nginx 返回首页，访问 `https://www.example.com/api/users` 时，则由提供 API 的 Pod 返回数据。

这两次请求的目的 IP 和端口都相同，仅根据 IP 和端口无法区分它们。以前我们可以在两组服务前面放一个 Nginx，通过 `server_name` 和 `location` 配置转发规则。在 Kubernetes 中，我们可以使用 Ingress 来描述这些规则。

#### Ingress

我们给这个网站配置一个 [Ingress](https://kubernetes.io/zh-cn/docs/concepts/services-networking/ingress/)。假设集群中已经安装了 Ingress Controller，对应的 IngressClass 名称为 `web`，两个 Service 和 Ingress 都在 default 命名空间下。

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: website
spec:
  ingressClassName: web
  tls:
  - hosts: [www.example.com]
    secretName: www-tls
  rules:
  - host: www.example.com
    http:
      paths:
      - path: /api
        pathType: Prefix
        backend:
          service:
            name: api-service
            port:
              number: 8080
      - path: /
        pathType: Prefix
        backend:
          service:
            name: nginx-service
            port:
              number: 80
```

这里的端口对应 Service 的 `port`。`Prefix` 按照 `/` 分隔的路径逐段匹配，如果有多条规则都能匹配，优先选择匹配路径较长的那条。比如 `/api/users` 同时匹配 `/` 和 `/api`，最终匹配到 `/api`。而 `/apiv2` 的第一段是 `apiv2`，只能匹配到 `/`。

Ingress 创建后，Ingress Controller 会监听 Ingress、Service、EndpointSlice 等资源的变化，根据这些信息配置反向代理或负载均衡器。只创建 Ingress 对象，集群中没有相应的控制器，配置的规则也就不会生效。

![浏览器通过同一个 HTTPS 入口访问网站，反向代理根据路径将请求转发给不同的后端](./images/ingress-routing.svg)

图中以反向代理通过 LoadBalancer 类型的 Service 对外提供访问为例。我们将 `www.example.com` 解析到负载均衡器的地址，访问首页时，请求的转发过程如下。

1. 浏览器和负载均衡器后面的反向代理建立 TLS 连接。这里负载均衡器只做四层转发。
2. 反向代理解密后，根据请求的 Host 和路径 `/` 匹配到 `nginx-service` 的 80 端口。
3. 反向代理根据配置选择一个 Nginx Pod，将请求转发给它，收到响应后再返回给浏览器。

这里我们在 Ingress 中配置的是 Service，实际转发时，有些实现会访问 Service 的 ClusterIP，有些实现会根据 EndpointSlice 中的地址直接访问 Pod。图中采用的是后一种方式。

#### HTTPS

在上面的配置中，`www-tls` 是和 Ingress 位于同一命名空间下的一个 Secret，类型为 `kubernetes.io/tls`。其中 `tls.crt` 存放网站的证书和中间证书，`tls.key` 存放相应的私钥。

浏览器和反向代理之间使用 HTTPS，反向代理访问后端 Nginx 时使用 HTTP，这种方式通常称为 **TLS 终止**。如果要求反向代理到后端这段通信也使用 HTTPS，还需要给后端配置证书，并让代理使用 HTTPS 访问后端、校验后端证书。

#### Gateway API

使用 Ingress 时，域名、路径和后端 Service 都可以在同一个对象中配置。遇到按请求头匹配、按比例分配流量等需求时，不同的 Ingress Controller 往往需要使用各自的注解来实现。更换 Ingress Controller 时，这些配置也需要跟着调整。

[Gateway API](https://kubernetes.io/docs/concepts/services-networking/gateway/) 将网关和路由规则分开定义。还是以上面的网站为例。

- **GatewayClass** 指定由哪个控制器管理这类网关。比如集群管理员安装好网关控制器后，提供了一个名为 `public` 的 GatewayClass。
- **Gateway** 定义网关使用的 GatewayClass、监听的端口、协议以及证书等。比如运维人员创建一个名为 `website` 的网关，监听 443 端口，使用 `www-tls` 证书。
- **HTTPRoute** 定义 HTTP 请求的匹配和转发规则。比如开发人员将 `www.example.com` 下的 `/api` 请求转发给 `api-service`，其他请求转发给 `nginx-service`。

将前面 Ingress 中的规则改为 Gateway 和 HTTPRoute，配置如下。

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: Gateway
metadata:
  name: website
spec:
  gatewayClassName: public
  listeners:
  - name: https
    protocol: HTTPS
    port: 443
    tls:
      mode: Terminate
      certificateRefs:
      - name: www-tls
---
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: website
spec:
  parentRefs:
  - name: website
  hostnames: [www.example.com]
  rules:
  - matches:
    - path:
        type: PathPrefix
        value: /api
    backendRefs:
    - name: api-service
      port: 8080
  - backendRefs:
    - name: nginx-service
      port: 80
```

HTTPRoute 通过 `parentRefs` 和 Gateway 关联，通过 `backendRefs` 指定后端 Service。第二条规则省略了 `matches`，默认匹配路径前缀 `/`。

![Gateway 引用 GatewayClass 和证书，HTTPRoute 关联 Gateway，并将两条路径分别指向对应的 Service](./images/gateway-api.svg)

比如后来我们又增加了一个专门提供图片下载的服务，只需要添加一条 `/images` 到相应 Service 的路由规则，原来监听的端口和证书都不用改。多个应用也可以各自维护 HTTPRoute，共用同一个网关。哪些命名空间下的路由可以关联到网关，由 Gateway 的监听器通过 `allowedRoutes` 控制，默认只允许同一命名空间下的路由关联。

目前 [Ingress API](https://kubernetes.io/docs/concepts/services-networking/ingress/) 仍然可以使用，新的功能主要在 Gateway API 中演进。Kubernetes 社区维护的 [ingress-nginx](https://kubernetes.io/blog/2026/03/30/kubernetes-v1-36-sneak-peek/#ingress-nginx-retirement) 已于 2026 年 3 月停止维护，这是 Ingress Controller 的一种实现。使用 Gateway API 也需要在集群中安装相应的资源定义和网关控制器。

### 小结

回到前面 3 个 Nginx Pod 的例子。如果 node2 上的 Pod 被删除，新创建的 Pod 被调度到了 node3，网络插件会给它分配 IP 地址，配置好相应的网络。等新的 Pod 就绪后，EndpointSlice 控制器会更新后端信息，kube-proxy 和入口处的反向代理也会相应地调整转发规则。

这期间，集群内的应用程序仍然通过 `nginx-service` 访问 Nginx，集群外的用户仍然通过 `www.example.com` 访问网站。如果应用程序通过 Headless Service 直接连接 Pod，就需要在重新建立连接时留意 DNS 记录的变化。
