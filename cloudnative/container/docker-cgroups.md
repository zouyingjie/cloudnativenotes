# 容器基础技术：cgroups

> 本篇基于 [cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) 进行介绍。对 cgroup v1 感兴趣的同学可以参考 [Control Groups version 1](https://docs.kernel.org/admin-guide/cgroup-v1/index.html) 和皓哥的 [Docker 基础技术：Linux CGroup](https://coolshell.cn/articles/17049.html)。

前面我们通过 [namespace](./docker-namespace.md) 实现了进程间的隔离，但运行在同一台机器上的容器仍然共享宿主机的 CPU、内存等资源。如果不对资源的使用做限制，一个容器中的程序出现内存泄漏，就有可能耗尽整台机器的内存。

为此，Linux 内核提供了 cgroup（Control Group，控制组）机制，对一组进程使用的资源进行管理，主要有如下功能：

- **资源限制**：限制进程可以使用的 CPU、内存、磁盘 I/O 等资源的上限。
- **优先级控制**：资源紧张时，按照权重分配 CPU、磁盘 I/O 等资源，优先保证重要的进程。
- **审计**：统计进程的资源使用情况，比如 CPU 使用时间、内存使用量等。
- **进程管理**：对一组进程做统一的挂起与恢复。

## 案例：cgroup 限制内存

我们先来看一个用 cgroup 限制进程内存使用的例子。下面的程序每秒分配 500 KiB 内存，连续分配 16 次。先直接运行程序，然后通过 cgroup 将其内存使用限制为 5 MiB，对比下两次的执行结果。

```c
// cgroup-mem-test.c
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(void)
{
    const int chunk_size = 500 * 1024;
    void *blocks[16];

    for (int i = 0; i < 16; i++) {
        blocks[i] = malloc(chunk_size);
        if (blocks[i] == NULL) {
            perror("malloc");
            return 1;
        }
        memset(blocks[i], 1, chunk_size);
        printf("[%d] - memory is allocated [%8d] KB\n",
               getpid(), (i + 1) * chunk_size / 1024);
        fflush(stdout);
        sleep(1);
    }
    for (int i = 0; i < 16; i++) {
        free(blocks[i]);
    }
    return 0;
}
```

这里每次调用 `malloc` 后，我们又通过 `memset` 将申请的内存写了一遍。这是因为 `malloc` 申请到一段虚拟地址后，Linux 可以等到程序真正往里面写数据时再[分配物理页](https://docs.kernel.org/admin-guide/mm/concepts.html#anonymous-memory)。

编译运行，可以看到程序执行完 16 次后，累计分配了 8000 KiB 内存。下面是部分输出，程序中打印的 KB 按 1024 字节计算。

```sh
$ gcc -O0 -Wall -o cgroup-mem-test cgroup-mem-test.c
$ ./cgroup-mem-test
[116459] - memory is allocated [     500] KB
[116459] - memory is allocated [    1000] KB
[116459] - memory is allocated [    1500] KB
...
[116459] - memory is allocated [    7000] KB
[116459] - memory is allocated [    7500] KB
[116459] - memory is allocated [    8000] KB
```

接下来创建一个控制组，将内存限制为 5 MiB。先确认下测试机上 cgroup 的版本和已经启用的控制器，第一条命令的输出应该是 `cgroup2`，第二条命令的输出中要有 `memory` 和 `cpu`。

```sh
findmnt -n -o FSTYPE /sys/fs/cgroup
cat /sys/fs/cgroup/cgroup.subtree_control
```

在 `/sys/fs/cgroup` 下新建一个目录，就创建了一个新的控制组，然后将内存上限写入 `memory.max` 文件。

```bash
cg=/sys/fs/cgroup/mygroup
sudo mkdir $cg

# 限制最大内存为 5 MiB，单位为字节
echo $((5 * 1024 * 1024)) | sudo tee $cg/memory.max
# 禁止使用 swap，避免内存被换出到磁盘，影响实验结果
echo 0 | sudo tee $cg/memory.swap.max
```

启动程序，等它运行几秒后，再将进程 ID 写入控制组的 `cgroup.procs` 文件，这样进程就加入到了该控制组。

```bash
./cgroup-mem-test &
pid=$!
sleep 4
echo $pid | sudo tee $cg/cgroup.procs
```

可以看到，程序运行一段时间后被 kill 掉了。

```sh
...
[118058] - memory is allocated [    6500] KB
[118058] - memory is allocated [    7000] KB
[1]    118058 killed     ./cgroup-mem-test
```

通过 `sudo journalctl -k` 查看内核日志，可以看到如下信息：

```sh
Mar 17 15:43:44 vm-01 kernel: Tasks state (memory values in pages):
Mar 17 15:43:44 vm-01 kernel: [  pid  ]   uid  tgid total_vm      rss pgtables_bytes swapents oom_score_adj name
Mar 17 15:43:44 vm-01 kernel: [ 118058]  1000 118058     2584     2196    61440        0             0 cgroup-mem-test
Mar 17 15:43:44 vm-01 kernel: oom-kill:constraint=CONSTRAINT_MEMCG,nodemask=(null),cpuset=mygroup,mems_allowed=0,oom_memcg=/mygroup,task_memcg=/mygroup,task=cgroup-mem-test,pid=118058,uid=1000
Mar 17 15:43:44 vm-01 kernel: Memory cgroup out of memory: Killed process 118058 (cgroup-mem-test) total-vm:10336kB, anon-rss:7160kB, file-rss:1624kB, shmem-rss:0kB, UID:1000 pgtables:60kB oom_score_adj:0
```

其中 `constraint=CONSTRAINT_MEMCG` 和 `oom_memcg=/mygroup` 表示这次 OOM（Out of Memory）是因为 `mygroup` 控制组的内存达到了上限，而不是整台机器的内存不够用了。

这里有个问题，内存上限明明是 5 MiB，为什么程序分配到 7000 KB 才被 kill 掉？原因在于程序是先启动，运行了几秒后才加入控制组的。**进程加入控制组之前已经使用的内存，依然计入原来的控制组**，并不会跟着进程一起迁移，具体可以参考内核文档中的 [Memory Ownership](https://docs.kernel.org/admin-guide/cgroup-v2.html#memory-ownership)。

因此更合理的方式是先加入控制组，再启动程序。比如下面的命令，先将当前 Shell 加入控制组，再通过 `exec` 将 Shell 替换为目标程序。`exec` 前后进程的 PID 不变，这样程序从一开始就处于控制组中了。容器也是同样的思路，先准备好控制组，再启动容器内的应用。

```bash
sudo sh -c 'echo $$ > /sys/fs/cgroup/mygroup/cgroup.procs; exec ./cgroup-mem-test'
```

控制组内发生 OOM 的情况可以通过 [memory.events](https://docs.kernel.org/admin-guide/cgroup-v2.html#memory-interface-files) 文件查看，主要有如下几个指标：

- **max**：内存使用量达到上限，触发内存回收的次数。
- **oom**：回收后内存依然不够用，进入 OOM 状态的次数。
- **oom_kill**：被 OOM Killer 杀掉的进程数。

实际工作中，如果容器莫名其妙的重启，应用日志里又没有任何报错，就可以看下 `oom_kill` 的值是否增加了。

## cgroup 术语

### 控制器（controller）

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/cgroup-v2-01.png)
图片来自：[cgroup2](https://facebookmicrosites.github.io/cgroup2/docs/overview.html)

控制器（controller）也叫子系统（subsystem），每个控制器负责一类资源的管理。比如上面我们用到的 `memory.max` 就是 memory 控制器提供的一个接口。下面是 cgroup v2 中常用的一些控制器。

| 控制器 | 主要功能 | 接口文件 |
| --- | --- | --- |
| cpu | 限制 CPU 时间、设置调度权重 | cpu.max, cpu.weight, cpu.stat |
| cpuset | 指定任务可以在哪些 CPU 上运行、使用哪些 NUMA 节点的内存 | cpuset.cpus, cpuset.mems |
| memory | 限制和统计内存使用量 | memory.max, memory.high, memory.current, memory.events |
| io | 控制块设备的读写带宽、每秒 I/O 次数等 | io.max, io.weight, io.stat |
| pids | 限制新建任务的数量，线程也计算在内 | pids.max, pids.current |
| hugetlb | 限制大页内存的使用 | hugetlb.2MB.max, hugetlb.2MB.current |
| rdma | 限制 RDMA 资源的使用 | rdma.max, rdma.current |

### 控制组（control group）

控制组就是将一组进程和一组资源限制关联起来。一个控制组中可以有多个进程，比如将两个程序都加入 `mygroup`，那么它们就共享 5 MiB 的内存额度。

同一个控制组也可以同时限制多种资源，比如还要限制 CPU 时间，修改 `mygroup` 下的 `cpu.max` 就可以了。

### 层级结构

cgroup v2 将控制组组织成一棵树。比如一个订单服务有两个进程，Web 进程对外提供下单接口，Worker 进程在后台导出订单报表。我们希望整个订单服务最多使用 64 MiB 内存，同时单个进程最多使用 48 MiB，避免导出报表时把内存占满，影响用户下单。

为此可以在前面创建的控制组下再创建两个子控制组，分别用来管理 Web 和 Worker 进程。这里要用到父控制组中的两个文件。

- `cgroup.controllers` 列出了当前控制组可以启用的控制器。
- `cgroup.subtree_control` 列出了当前控制组已经为子控制组启用的控制器。新创建的控制组中这个文件默认是空的。

要在子控制组中使用 `cpu.max` 和 `memory.max`，就需要在父控制组的 `cgroup.subtree_control` 中写入 `+cpu +memory`。如果要禁用某个控制器，则使用 `-` 符号。

```bash
# 将父控制组的内存上限由 5 MiB 调整为 64 MiB
echo $((64 * 1024 * 1024)) | sudo tee "$cg/memory.max"
echo '+cpu +memory' | sudo tee "$cg/cgroup.subtree_control"

# 创建两个子控制组，分别限制为 48 MiB
sudo mkdir "$cg/web" "$cg/worker"
echo $((48 * 1024 * 1024)) | sudo tee "$cg/web/memory.max" "$cg/worker/memory.max"
```

这里有两点需要注意。

1. 子控制组只能在父控制组的基础上做进一步的限制，不能放宽。比如 Web 已经使用了 40 MiB，那么 Worker 最多还能使用 24 MiB，即使把 `worker/memory.max` 设置为 `max` 也是一样的。
2. 除了根控制组外，一个控制组为子控制组启用 memory 等控制器后，自己就不能再直接包含进程，进程要放到子控制组中。因此执行上面的命令前，要确保 `mygroup` 中的程序已经退出。内核文档中称之为 [No Internal Process Constraint](https://docs.kernel.org/admin-guide/cgroup-v2.html#no-internal-process-constraint)。

下图是一个通过层级结构来管理不同服务的例子。

![](https://pub-08b57ed9c8ce4fadab4077a9d577e857.r2.dev/cgroup-v2-02.png)
图片来自：[cgroup2](https://facebookmicrosites.github.io/cgroup2/docs/overview.html)

### 任务（task）

Linux 内核调度的一个任务（task）可以是一个单线程进程，也可以是多线程进程中的一个线程。每个控制组下都可以看到两个文件，`cgroup.procs` 和 `cgroup.threads`，前者记录进程 ID，后者记录线程 ID。

默认情况下，同一个进程的所有线程都在同一个控制组中。往 `cgroup.procs` 写入进程 ID 时，进程的所有线程都会一起迁移，已经创建的子进程则不受影响。

比如 Web 进程启动后先 fork 了 4 个子进程，这时再将 Web 进程加入 `web` 控制组，4 个子进程依然在原来的控制组中。如果先加入再 fork，4 个子进程就都属于 `web` 控制组了。这也是前面建议先加入控制组再启动程序的另一个原因。

如果想单独限制某个线程的 CPU 使用时间，cgroup v2 还提供了 [threaded 模式](https://docs.kernel.org/admin-guide/cgroup-v2.html#threads)，可以通过 `cgroup.threads` 在同一个 threaded domain 内迁移线程。目前只有部分控制器支持这个功能，比如 cpu 支持，memory 就不支持。

### 文件系统

我们通过 `mkdir` 创建控制组后，目录下就有了 `cgroup.procs`、`memory.max` 等文件。下面是笔者在测试机上执行 `ls -l` 的部分输出。

```sh
# ubuntu @ vm-01 in /sys/fs/cgroup/mygroup [15:56:35]
$ ll
total 0
-r--r--r-- 1 root root 0 Mar 17 15:56 cgroup.controllers
-rw-r--r-- 1 root root 0 Mar 17 15:56 cgroup.freeze
-rw-r--r-- 1 root root 0 Mar 17 15:43 cgroup.procs
-rw-r--r-- 1 root root 0 Mar 17 15:56 cgroup.subtree_control
-rw-r--r-- 1 root root 0 Mar 17 15:56 cgroup.threads
-rw-r--r-- 1 root root 0 Mar 17 15:56 cpu.max
-r--r--r-- 1 root root 0 Mar 17 15:56 cpu.stat
-rw-r--r-- 1 root root 0 Mar 17 15:56 cpu.weight
-r--r--r-- 1 root root 0 Mar 17 15:28 memory.current
-r--r--r-- 1 root root 0 Mar 17 15:56 memory.events
-rw-r--r-- 1 root root 0 Mar 17 15:35 memory.max
```

可以看到，上述文件的大小都是 0，但通过 `cat` 读取 `memory.max`，依然可以读到刚才设置的值。这是因为挂载在 `/sys/fs/cgroup` 下的 `cgroup2` 是一个虚拟文件系统。在该目录下创建一个子目录，内核就创建一个控制组，并提供相应的接口文件。读取 `memory.max` 时，内核返回该控制组的内存上限，往这个文件中写入一个数字，内核就修改相应的限制。以 `cgroup.` 开头的文件是 cgroup 本身提供的接口，比如可以通过 `cgroup.freeze` 暂停和恢复组内的进程。

### Cgroup namespace

通过 `/proc/<pid>/cgroup` 可以查看某个进程所属的控制组，输出中 `0::` 后面跟的就是它在 cgroup v2 中的路径。

上一篇提到的 [Cgroup namespace](https://man7.org/linux/man-pages/man7/cgroup_namespaces.7.html) 隔离的就是进程看到的控制组路径。比如一个进程在宿主机上查看 `/proc/self/cgroup`，输出为 `0::/mygroup`。如果该进程创建一个新的 Cgroup namespace，原来的 `/mygroup` 就成了它看到的根目录。此时再查看，输出就变成了 `0::/`。这样容器内的进程就不知道自己在宿主机上的控制组路径，但之前设置的资源限制依然有效。

## 案例：cgroup 限制 CPU

使用 Docker 启动容器时，我们可以通过 [`--cpus=0.5`](https://docs.docker.com/engine/containers/resource_constraints/#cpu) 限制容器最多使用半个 CPU。这个限制是通过控制一段时间内进程可以使用的 CPU 时间来实现的。

具体对应的是控制组中的 [cpu.max](https://docs.kernel.org/admin-guide/cgroup-v2.html#cpu-interface-files) 文件，其默认值为 `max 100000`。第二个参数表示分配 CPU 时间的周期，单位为微秒，100000 微秒即 100 毫秒。第一个参数表示每个周期内可以使用的 CPU 时间，`max` 表示当前控制组不做额外限制。如果将其修改为 50000，就表示每 100 毫秒，组里的进程加起来可以使用 50 毫秒的 CPU 时间，也就是半个 CPU。

下面用 Python 写一个循环，在 `worker` 控制组中持续运行 5 秒钟，对比程序执行前后控制组使用的 CPU 时间。

```bash
echo '50000 100000' | sudo tee "$cg/worker/cpu.max"
sudo cat "$cg/worker/cpu.stat"

cat > cpu-test.py <<'EOF'
import time
end = time.monotonic() + 5
while time.monotonic() < end:
    pass
EOF

sudo sh -c 'echo $$ > /sys/fs/cgroup/mygroup/worker/cgroup.procs; exec python3 cpu-test.py'

sudo cat "$cg/worker/cpu.stat"
```

`cpu.stat` 中主要看下面几个值：

- **usage_usec**：累计使用的 CPU 时间，单位是微秒。程序运行了 5 秒，但只能使用半个 CPU，因此这个值大约增加 2.5 秒。
- **nr_periods**：经过的周期数。
- **nr_throttled**：配额用完，受到限流的次数。

需要注意的是，配额是整个控制组共用的。比如 Worker 用两个线程同时导出报表，各占一个 CPU，那么只需要 25 毫秒就把 50 毫秒的配额用完了，剩下的 75 毫秒即使机器有空闲的 CPU，也只能等待。具体可以参考 Linux 内核文档中的 [CFS Bandwidth Control](https://docs.kernel.org/scheduler/sched-bwc.html)。

有时我们只希望在 CPU 繁忙时优先处理用户下单的请求，空闲时 Worker 依然可以充分利用 CPU。这时可以去掉 Worker 的 CPU 配额限制，分别设置 `web` 和 `worker` 的 `cpu.weight`。

比如两者的权重分别为 200 和 100，当它们持续争用同一个 CPU 时，Web 分到的 CPU 时间大约是 Worker 的两倍。Web 没有请求时，Worker 可以独自使用这个 CPU。

因此在排查容器内服务响应慢的问题时，不能只看宿主机的 CPU 使用率。比如订单接口的 P99 突然升高，宿主机的 CPU 使用率却只有 20%，这时可以看下 `nr_throttled` 是否在持续增加，如果是，说明服务受到了 CPU 限流，需要调整配额或者优化程序。

实验完成后，等组内的进程都退出，从下往上依次删除这几个控制组。

```bash
sudo rmdir $cg/web $cg/worker
sudo rmdir $cg
```

前面我们通过 namespace 实现了进程间的隔离，通过 cgroup 限制了进程的资源使用，但在几个实验中启动的 Shell 用的都是宿主机上的 `/bin/bash`。下一篇我们来介绍下容器的根文件系统。

[下一篇：容器的文件系统](docker-filesystem.md)
