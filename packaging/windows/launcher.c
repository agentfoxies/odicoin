/*
 * Odicoin launcher for Windows.
 *
 * Double-click Odicoin.exe: starts Tor if needed, the node (P2P 8334, RPC
 * 8434) and the web dashboard (8080) in the background, then opens the
 * dashboard in the browser.
 *
 * A copy named "Stop Odicoin.exe" stops the Odicoin node and dashboard.
 *
 * Needs the odicoin repo (C:\Users\<you>\odicoin, next to this exe, or
 * ODICOIN_HOME) and Python 3 with the ecdsa package.
 */
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <shellapi.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>

/* Comma-separated seed peers. Add more seeds here as the network grows. */
#define ONION "zfqwoqovfj3krfe7vqy7b3kpfiqoeupppg72yxjmukcqi2eg5w4mx4qd.onion:8333"
#define NODE_PORT 8334
#define RPC_PORT 8434
#define WEB_PORT 8080
#define TOR_PORT 9050
#define DASHBOARD_URL "http://127.0.0.1:8080/"
#define MAXBUF 2048

static void msg_box(const char *text, UINT icon) {
    MessageBoxA(NULL, text, "Odicoin", MB_OK | icon);
}

static int port_open(int port) {
    SOCKET s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (s == INVALID_SOCKET) return 0;
    struct sockaddr_in a;
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_port = htons((u_short)port);
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    u_long nb = 1;
    ioctlsocket(s, FIONBIO, &nb);
    int ok = 0;
    if (connect(s, (struct sockaddr *)&a, sizeof a) == 0) {
        ok = 1;
    } else if (WSAGetLastError() == WSAEWOULDBLOCK) {
        fd_set wf;
        FD_ZERO(&wf);
        FD_SET(s, &wf);
        struct timeval tv;
        tv.tv_sec = 0;
        tv.tv_usec = 300000;
        if (select(0, NULL, &wf, NULL, &tv) > 0) {
            int err = 0, len = sizeof err;
            getsockopt(s, SOL_SOCKET, SO_ERROR, (char *)&err, &len);
            if (err == 0) ok = 1;
        }
    }
    closesocket(s);
    return ok;
}

static int wait_port(int port, int seconds) {
    int i, n = seconds * 5;
    for (i = 0; i < n; i++) {
        if (port_open(port)) return 1;
        Sleep(200);
    }
    return port_open(port);
}

static int repo_ok(const char *dir) {
    char p[MAXBUF];
    if (!dir || !dir[0]) return 0;
    snprintf(p, sizeof p, "%s\\coin\\cli.py", dir);
    if (GetFileAttributesA(p) == INVALID_FILE_ATTRIBUTES) return 0;
    snprintf(p, sizeof p, "%s\\config.json", dir);
    return GetFileAttributesA(p) != INVALID_FILE_ATTRIBUTES;
}

static int find_repo(char *out, size_t n) {
    char env[MAX_PATH];
    if (GetEnvironmentVariableA("ODICOIN_HOME", env, sizeof env) && repo_ok(env)) {
        snprintf(out, n, "%s", env);
        return 1;
    }

    char exe[MAX_PATH], dir[MAX_PATH], parent[MAX_PATH];
    GetModuleFileNameA(NULL, exe, sizeof exe);
    snprintf(dir, sizeof dir, "%s", exe);
    char *slash = strrchr(dir, '\\');
    if (slash) *slash = 0;
    if (repo_ok(dir)) {
        snprintf(out, n, "%s", dir);
        return 1;
    }
    snprintf(parent, sizeof parent, "%s", dir);
    slash = strrchr(parent, '\\');
    if (slash) {
        *slash = 0;
        if (repo_ok(parent)) {
            snprintf(out, n, "%s", parent);
            return 1;
        }
    }

    char home[MAX_PATH], cand[MAXBUF];
    if (GetEnvironmentVariableA("USERPROFILE", home, sizeof home)) {
        snprintf(cand, sizeof cand, "%s\\odicoin", home);
        if (repo_ok(cand)) {
            snprintf(out, n, "%s", cand);
            return 1;
        }
    }
    const char *fixed[] = { "C:\\Users\\hmawg\\odicoin", "C:\\odicoin", NULL };
    for (int i = 0; fixed[i]; i++) {
        if (repo_ok(fixed[i])) {
            snprintf(out, n, "%s", fixed[i]);
            return 1;
        }
    }
    return 0;
}

static int probe_python(const char *prog, const char *pre) {
    char cmd[MAXBUF];
    snprintf(cmd, sizeof cmd, "\"%s\" %s-c \"import ecdsa\"", prog, pre);
    STARTUPINFOA si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof si);
    si.cb = sizeof si;
    ZeroMemory(&pi, sizeof pi);
    if (!CreateProcessA(NULL, cmd, NULL, NULL, FALSE, CREATE_NO_WINDOW,
                        NULL, NULL, &si, &pi)) {
        return 0;
    }
    DWORD w = WaitForSingleObject(pi.hProcess, 15000);
    DWORD code = 1;
    if (w == WAIT_OBJECT_0) GetExitCodeProcess(pi.hProcess, &code);
    else TerminateProcess(pi.hProcess, 1);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return w == WAIT_OBJECT_0 && code == 0;
}

static int find_python(char *prog, size_t n, char *pre, size_t pn) {
    char env[MAX_PATH];
    pre[0] = 0;
    if (GetEnvironmentVariableA("ODICOIN_PYTHON", env, sizeof env) &&
        probe_python(env, "")) {
        snprintf(prog, n, "%s", env);
        return 1;
    }
    const char *names[] = { "python.exe", "python3.exe", NULL };
    for (int i = 0; names[i]; i++) {
        char full[MAX_PATH];
        if (SearchPathA(NULL, names[i], NULL, sizeof full, full, NULL) &&
            probe_python(full, "")) {
            snprintf(prog, n, "%s", full);
            return 1;
        }
    }
    char py[MAX_PATH];
    if (SearchPathA(NULL, "py.exe", NULL, sizeof py, py, NULL) &&
        probe_python(py, "-3 ")) {
        snprintf(prog, n, "%s", py);
        snprintf(pre, pn, "-3 ");
        return 1;
    }
    return 0;
}

static int make_dirs(const char *path) {
    char tmp[MAXBUF];
    snprintf(tmp, sizeof tmp, "%s", path);
    char *p = tmp;
    if (strlen(tmp) > 3 && tmp[1] == ':') p = tmp + 3;
    for (; *p; p++) {
        if (*p == '\\') {
            *p = 0;
            CreateDirectoryA(tmp, NULL);
            *p = '\\';
        }
    }
    if (CreateDirectoryA(tmp, NULL)) return 1;
    return GetLastError() == ERROR_ALREADY_EXISTS;
}

static void write_pid(const char *run, const char *name, DWORD pid) {
    char p[MAXBUF];
    snprintf(p, sizeof p, "%s\\%s", run, name);
    FILE *f = fopen(p, "w");
    if (f) {
        fprintf(f, "%lu\n", (unsigned long)pid);
        fclose(f);
    }
}

/* Start a console program with no visible window, appending output to log. */
static int spawn_hidden(const char *cmdline, const char *cwd,
                        const char *logpath, DWORD *pid_out) {
    char cmd[MAXBUF * 2];
    snprintf(cmd, sizeof cmd, "%s", cmdline);

    SECURITY_ATTRIBUTES sa;
    sa.nLength = sizeof sa;
    sa.lpSecurityDescriptor = NULL;
    sa.bInheritHandle = TRUE;

    HANDLE log = CreateFileA(logpath, FILE_APPEND_DATA,
                             FILE_SHARE_READ | FILE_SHARE_WRITE, &sa,
                             OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (log == INVALID_HANDLE_VALUE) return 0;
    HANDLE nul = CreateFileA("NUL", GENERIC_READ,
                             FILE_SHARE_READ | FILE_SHARE_WRITE, &sa,
                             OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);

    STARTUPINFOA si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof si);
    si.cb = sizeof si;
    si.dwFlags = STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;
    si.hStdInput = (nul == INVALID_HANDLE_VALUE) ? NULL : nul;
    si.hStdOutput = log;
    si.hStdError = log;
    ZeroMemory(&pi, sizeof pi);

    BOOL ok = CreateProcessA(NULL, cmd, NULL, NULL, TRUE,
                             CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
                             NULL, cwd, &si, &pi);
    CloseHandle(log);
    if (nul != INVALID_HANDLE_VALUE) CloseHandle(nul);
    if (!ok) return 0;
    if (pid_out) *pid_out = pi.dwProcessId;
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 1;
}

static DWORD run_hidden_wait(const char *cmdline, DWORD timeout_ms) {
    char cmd[MAXBUF * 2];
    snprintf(cmd, sizeof cmd, "%s", cmdline);
    STARTUPINFOA si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof si);
    si.cb = sizeof si;
    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;
    ZeroMemory(&pi, sizeof pi);
    if (!CreateProcessA(NULL, cmd, NULL, NULL, FALSE, CREATE_NO_WINDOW,
                        NULL, NULL, &si, &pi)) {
        return (DWORD)-1;
    }
    DWORD w = WaitForSingleObject(pi.hProcess, timeout_ms);
    DWORD code = (DWORD)-1;
    if (w == WAIT_OBJECT_0) GetExitCodeProcess(pi.hProcess, &code);
    else TerminateProcess(pi.hProcess, 1);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return code;
}

static int name_has_tor(const char *s) {
    char low[260];
    size_t i;
    for (i = 0; s[i] && i < sizeof low - 1; i++) {
        low[i] = (char)tolower((unsigned char)s[i]);
    }
    low[i] = 0;
    return strstr(low, "tor") != NULL;
}

static int find_tor_in(const char *dir, int depth, int tor_named_dirs,
                       char *out, size_t n) {
    char pat[MAXBUF];
    snprintf(pat, sizeof pat, "%s\\*", dir);
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat, &fd);
    if (h == INVALID_HANDLE_VALUE) return 0;
    int found = 0;
    do {
        if (!strcmp(fd.cFileName, ".") || !strcmp(fd.cFileName, "..")) continue;
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            if (depth > 0 && (!tor_named_dirs || name_has_tor(fd.cFileName))) {
                char sub[MAXBUF];
                snprintf(sub, sizeof sub, "%s\\%s", dir, fd.cFileName);
                if (find_tor_in(sub, depth - 1, 0, out, n)) {
                    found = 1;
                    break;
                }
            }
        } else if (_stricmp(fd.cFileName, "tor.exe") == 0) {
            snprintf(out, n, "%s\\%s", dir, fd.cFileName);
            found = 1;
            break;
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
    return found;
}

static int find_tor(const char *repo, const char *exe_dir, char *out, size_t n) {
    char env[MAX_PATH];
    if (GetEnvironmentVariableA("ODICOIN_TOR", env, sizeof env) &&
        GetFileAttributesA(env) != INVALID_FILE_ATTRIBUTES) {
        snprintf(out, n, "%s", env);
        return 1;
    }

    const char *roots[2] = { repo, exe_dir };
    for (int i = 0; i < 2; i++) {
        if (roots[i] && roots[i][0] && find_tor_in(roots[i], 4, 0, out, n))
            return 1;
    }

    char exe[MAX_PATH], desktop[MAXBUF], local[MAXBUF];
    GetModuleFileNameA(NULL, exe, sizeof exe);
    char *slash = strrchr(exe, '\\');
    if (slash) *slash = 0;
    snprintf(desktop, sizeof desktop, "%s\\Desktop", exe);
    char home[MAX_PATH];
    if (GetEnvironmentVariableA("USERPROFILE", home, sizeof home)) {
        snprintf(desktop, sizeof desktop, "%s\\Desktop", home);
    }
    if (find_tor_in(desktop, 5, 1, out, n)) return 1;

    if (GetEnvironmentVariableA("LOCALAPPDATA", local, sizeof local)) {
        char cand[MAXBUF];
        snprintf(cand, sizeof cand,
                 "%s\\Tor Browser\\Browser\\TorBrowser\\Tor\\tor.exe", local);
        if (GetFileAttributesA(cand) != INVALID_FILE_ATTRIBUTES) {
            snprintf(out, n, "%s", cand);
            return 1;
        }
    }
    return 0;
}

static void stop_everything(void) {
    const char *ps =
        "powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -Command \""
        "Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' "
        "-and $_.CommandLine -match 'coin (serve|web|pos)' } | ForEach-Object { "
        "Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }\"";
    run_hidden_wait(ps, 20000);
    msg_box("Odicoin node and dashboard stopped.", MB_ICONINFORMATION);
}

int WINAPI WinMain(HINSTANCE hInst, HINSTANCE hPrev, LPSTR lpCmd, int nShow) {
    (void)hInst;
    (void)hPrev;
    (void)lpCmd;
    (void)nShow;

    WSADATA wsa;
    WSAStartup(MAKEWORD(2, 2), &wsa);

    char exe[MAX_PATH], exe_dir[MAX_PATH];
    GetModuleFileNameA(NULL, exe, sizeof exe);
    char base[MAX_PATH];
    snprintf(base, sizeof base, "%s", exe);
    char *slash = strrchr(base, '\\');
    char *name = slash ? slash + 1 : base;
    snprintf(exe_dir, sizeof exe_dir, "%s", exe);
    char *es = strrchr(exe_dir, '\\');
    if (es) *es = 0;
    for (char *c = name; *c; c++) *c = (char)tolower((unsigned char)*c);
    int stop_mode = strstr(name, "stop") != NULL;

    char repo[MAX_PATH];
    if (!find_repo(repo, sizeof repo)) {
        msg_box("Could not find the Odicoin folder.\n\n"
                "Keep Odicoin.exe in your odicoin folder (for example "
                "C:\\Users\\hmawg\\odicoin), or put coin\\cli.py in a folder "
                "named odicoin in your user folder, or set ODICOIN_HOME.",
                MB_ICONERROR);
        return 1;
    }

    if (stop_mode) {
        stop_everything();
        return 0;
    }

    char run[MAXBUF], log[MAXBUF], cmd[MAXBUF * 2], err[MAXBUF * 2];
    snprintf(run, sizeof run, "%s\\.run", repo);
    make_dirs(run);

    int tor_warn = 0;
    if (!port_open(TOR_PORT)) {
        char tor[MAXBUF];
        if (find_tor(repo, exe_dir, tor, sizeof tor)) {
            snprintf(log, sizeof log, "%s\\tor.log", run);
            char tor_dir[MAXBUF];
            snprintf(tor_dir, sizeof tor_dir, "%s", tor);
            char *ts = strrchr(tor_dir, '\\');
            if (ts) *ts = 0;
            snprintf(cmd, sizeof cmd, "\"%s\"", tor);
            DWORD pid = 0;
            if (spawn_hidden(cmd, tor_dir, log, &pid)) {
                write_pid(run, "tor.pid", pid);
                wait_port(TOR_PORT, 20);
            }
        }
        if (!port_open(TOR_PORT)) tor_warn = 1;
    }

    char py[MAX_PATH], pre[16];
    if (!find_python(py, sizeof py, pre, sizeof pre)) {
        msg_box("Python 3 with the 'ecdsa' package was not found.\n\n"
                "Install Python 3 from python.org, then run:\n"
                "  python -m pip install ecdsa\n\n"
                "and double-click Odicoin.exe again.",
                MB_ICONERROR);
        return 1;
    }

    if (!port_open(RPC_PORT)) {
        snprintf(log, sizeof log, "%s\\node.log", run);
        snprintf(cmd, sizeof cmd,
                 "\"%s\" %s-m coin serve --port %d --rpc-port %d --peer %s",
                 py, pre, NODE_PORT, RPC_PORT, ONION);
        DWORD pid = 0;
        if (!spawn_hidden(cmd, repo, log, &pid)) {
            snprintf(err, sizeof err,
                     "Could not start the Odicoin node.\n\nCommand: %s\nLog: %s",
                     cmd, log);
            msg_box(err, MB_ICONERROR);
            return 1;
        }
        write_pid(run, "node.pid", pid);
        if (!wait_port(RPC_PORT, 90)) {
            snprintf(err, sizeof err,
                     "The Odicoin node did not start within 90 seconds.\n\n"
                     "See the log:\n%s", log);
            msg_box(err, MB_ICONERROR);
            return 1;
        }
    }

    if (!port_open(WEB_PORT)) {
        snprintf(log, sizeof log, "%s\\web.log", run);
        snprintf(cmd, sizeof cmd,
                 "\"%s\" %s-m coin web --port %d --rpc 127.0.0.1:%d",
                 py, pre, WEB_PORT, RPC_PORT);
        DWORD pid = 0;
        if (!spawn_hidden(cmd, repo, log, &pid)) {
            snprintf(err, sizeof err,
                     "Could not start the Odicoin dashboard.\n\nCommand: %s\nLog: %s",
                     cmd, log);
            msg_box(err, MB_ICONERROR);
            return 1;
        }
        write_pid(run, "web.pid", pid);
        if (!wait_port(WEB_PORT, 90)) {
            snprintf(err, sizeof err,
                     "The Odicoin dashboard did not start within 90 seconds.\n\n"
                     "See the log:\n%s", log);
            msg_box(err, MB_ICONERROR);
            return 1;
        }
    }

    HINSTANCE r = ShellExecuteA(NULL, "open", DASHBOARD_URL, NULL, NULL,
                                SW_SHOWNORMAL);
    if ((INT_PTR)r <= 32) {
        snprintf(err, sizeof err,
                 "The node and dashboard are running, but the browser could "
                 "not be opened. Open this address manually:\n\n%s",
                 DASHBOARD_URL);
        msg_box(err, MB_ICONWARNING);
    }

    if (tor_warn) {
        msg_box("Odicoin is running, but Tor (SOCKS 127.0.0.1:9050) is not.\n\n"
                "Without Tor this PC cannot connect to the Mac. Start Tor "
                "(tor.exe), then run Odicoin.exe again. The dashboard still "
                "works locally.",
                MB_ICONWARNING);
    }

    WSACleanup();
    return 0;
}
