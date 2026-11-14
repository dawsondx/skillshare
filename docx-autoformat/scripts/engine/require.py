# -*- coding: utf-8 -*-
"""启动前的依赖检查。

只有一个硬依赖：python-docx。缺了的话，给出的错误信息必须是**可以直接复制
执行的命令**，而不是一句「请安装依赖」—— 后者会让不写代码的人卡在这里。

**默认自动装上。** 这个 skill 是给智能体调用的，调用它的人多半不写代码 ——
弹一句「请先 pip install python-docx」等于让他卡死在第一步。装的是一个几百 KB
的纯 Python 包，没有副作用，值得替他装。

不想让它动环境：`AF_NO_AUTO_INSTALL=1`，那时会打印可以直接复制的命令。
"""

import importlib
import os
import subprocess
import sys

HARD = [('docx', 'python-docx', '生成和读取 .docx')]


def _pip_install(pkg):
    """先常规装，失败再加 --break-system-packages 重试。

    新版 Debian/Ubuntu 的系统 Python 是 externally-managed，直接 pip install
    会被拒。这是普通用户最常卡住的一步，所以自动重试一次。"""
    base = [sys.executable, '-m', 'pip', 'install', pkg]
    for args in (base, base + ['--break-system-packages']):
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=300)
            if r.returncode == 0:
                return True
        except Exception:                       # noqa: BLE001
            pass
    return False


def preflight(auto=None):
    """检查硬依赖。缺失时按需自动安装，装不上就给出明确指引并退出。"""
    missing = []
    for mod, pkg, why in HARD:
        try:
            __import__(mod)
        except ImportError:
            missing.append((mod, pkg, why))
    if not missing:
        return

    if auto is None:
        off = os.environ.get('AF_NO_AUTO_INSTALL', '').lower() in ('1', 'true', 'yes')
        auto = not off

    if auto:
        for mod, pkg, _why in missing:
            print(f'缺少 {pkg}（{_why}），正在自动安装 …', file=sys.stderr)
            if _pip_install(pkg):
                print(f'  {pkg} 安装完成', file=sys.stderr)
            else:
                _bail([(mod, pkg, _why)])
        # 装完再验一次。**必须先清导入缓存** —— 解释器把「找不到 docx」这个
        # 结果缓存住了，pip 刚写进 site-packages 的东西它看不见。
        import importlib
        importlib.invalidate_caches()
        for mod, pkg, why in missing:
            try:
                __import__(mod)
            except ImportError:
                _bail([(mod, pkg, why)])
        return

    _bail(missing)


def _has_pip():
    try:
        return subprocess.run([sys.executable, '-m', 'pip', '--version'],
                              capture_output=True, timeout=30).returncode == 0
    except Exception:                           # noqa: BLE001
        return False


def _bail(missing):
    pkgs = ' '.join(p for _m, p, _w in missing)
    if not _has_pip():
        # 没有 pip 是另一回事，别让人对着「pip install …」发呆
        print('\n这个 Python 环境里没有 pip，装不了依赖。', file=sys.stderr)
        print(f'\n  当前解释器：{sys.executable}', file=sys.stderr)
        print('\n换一个带 pip 的 Python，或者先装上 pip：\n', file=sys.stderr)
        print('    python3 -m ensurepip --upgrade', file=sys.stderr)
        print(f'\n然后：pip install {pkgs}\n', file=sys.stderr)
        sys.exit(2)
    print('\n缺少必需依赖：', file=sys.stderr)
    for _mod, pkg, why in missing:
        print(f'  - {pkg}（{why}）', file=sys.stderr)
    print('\n装上它：\n', file=sys.stderr)
    print(f'    pip install {pkgs}', file=sys.stderr)
    print(f'\n如果提示 externally-managed-environment，改用：\n', file=sys.stderr)
    print(f'    pip install {pkgs} --break-system-packages', file=sys.stderr)
    print('\n（脚本本来会自动装，是自动安装失败或被 AF_NO_AUTO_INSTALL 关掉了）',
          file=sys.stderr)
    print(f'\n完整环境检查：python3 scripts/doctor.py\n', file=sys.stderr)
    sys.exit(2)


# --------------------------------------------------------------------------
# 系统级可选组件：graphviz
# --------------------------------------------------------------------------

# 装过一次就别再试第二次（失败也算试过）。
_SYS_TRIED = set()


def _run(cmd, timeout=180):
    import subprocess
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL)
        return r.returncode == 0, (r.stdout or '') + (r.stderr or '')
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)


def install_hint(tool='graphviz'):
    """按**当前系统**给一条能直接复制的命令，不罗列三个平台。"""
    import platform
    s = platform.system()
    if s == 'Darwin':
        return f'brew install {tool}'
    if s == 'Windows':
        return (f'winget install graphviz'
                if tool == 'graphviz' else f'winget install {tool}')
    return f'sudo apt install {tool}   # 或 dnf/yum install {tool}'


def ensure_graphviz(auto=None, quiet=False):
    """确保 `dot` 可用。返回 (可用吗, 说明)。

    **为什么不能无条件自动装。** graphviz 是系统级软件，装它要管理员权限：
    Linux 要 sudo（多半会停下来等密码，脚本就挂在那儿）、Windows 会弹 UAC、
    macOS 要先有 brew。这和「pip 装个几百 KB 的纯 Python 包」性质完全不同 ——
    那个只动 skill 自己的运行环境，这个动的是用户整台机器。

    **pip 上没有替代品。** `pip install graphviz` 装的只是调用系统 `dot` 的
    封装，包里一个可执行文件都没有（实测确认过）。

    所以策略是：**能无痛装就真的装，装不了就立刻放弃、给一条能复制的命令。**

    「无痛」= 当前是 root，或者 `sudo -n` 免密可用。全程 `-y` 非交互、
    stdin 接 /dev/null、带超时 —— 绝不会停在那儿等用户输密码。

    完全禁掉：环境变量 `AF_NO_SYSTEM_INSTALL=1`。
    """
    import os
    import platform
    import shutil

    if shutil.which('dot'):
        return True, None
    if 'graphviz' in _SYS_TRIED:
        return False, f'装不上，手动跑：{install_hint()}'
    _SYS_TRIED.add('graphviz')

    if auto is None:
        auto = os.environ.get('AF_NO_SYSTEM_INSTALL', '').lower() \
            not in ('1', 'true', 'yes')
    if not auto:
        return False, f'没装 graphviz（自动安装已禁用）。手动跑：{install_hint()}'

    system = platform.system()
    cmds = []
    if system == 'Linux':
        root = (os.geteuid() == 0) if hasattr(os, 'geteuid') else False
        sudo_ok = False
        if not root and shutil.which('sudo'):
            sudo_ok, _ = _run(['sudo', '-n', 'true'], timeout=10)
        pre = [] if root else (['sudo', '-n'] if sudo_ok else None)
        if pre is None:
            return False, (f'没装 graphviz，而且当前用户没有免密 sudo，'
                           f'不能自动装（自动装会停下来等密码）。'
                           f'手动跑：{install_hint()}')
        if shutil.which('apt-get'):
            cmds = [pre + ['apt-get', 'install', '-y', '-q', 'graphviz']]
        elif shutil.which('dnf'):
            cmds = [pre + ['dnf', 'install', '-y', 'graphviz']]
        elif shutil.which('yum'):
            cmds = [pre + ['yum', 'install', '-y', 'graphviz']]
        elif shutil.which('apk'):
            cmds = [pre + ['apk', 'add', '--no-cache', 'graphviz']]
    elif system == 'Darwin' and shutil.which('brew'):
        cmds = [['brew', 'install', 'graphviz']]
    elif system == 'Windows':
        if shutil.which('winget'):
            cmds = [['winget', 'install', '--id', 'Graphviz.Graphviz',
                     '-e', '--silent', '--accept-package-agreements',
                     '--accept-source-agreements']]
        elif shutil.which('choco'):
            cmds = [['choco', 'install', 'graphviz', '-y']]

    if not cmds:
        return False, (f'没装 graphviz，也没找到能用的包管理器。'
                       f'手动跑：{install_hint()}')

    if not quiet:
        print(f'正在安装 graphviz（流程图渲染会好很多）：{" ".join(cmds[0])}',
              file=sys.stderr)
    for cmd in cmds:
        okk, out = _run(cmd)
        if okk and shutil.which('dot'):
            return True, 'graphviz 已自动装好'
    return False, (f'graphviz 自动安装没成功。手动跑：{install_hint()}'
                   f'\n        （{out.strip().splitlines()[-1][:120]}）'
                   if out else f'手动跑：{install_hint()}')
