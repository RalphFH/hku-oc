// SPDX-License-Identifier: MIT
// macOS Keychain integration. Build with ./install.sh.
#import <Foundation/Foundation.h>
#import <Security/Security.h>
#include <readpassphrase.h>
#include <unistd.h>
#include <sys/resource.h>
#include <err.h>
#include <poll.h>
#include <errno.h>
#include <signal.h>
#include <string.h>
#include <mach-o/dyld.h>

#define KEY(x) ((__bridge NSString *)(x))
// The production binary never accepts the client, proxy or gateway from
// command-line options or environment variables.
#ifndef OC_CLIENT
#define OC_CLIENT "/opt/homebrew/bin/openconnect"
#endif
#ifndef OC_PROXY
#define OC_PROXY "/opt/homebrew/bin/ocproxy"
#endif

#ifdef HKU_OC_TESTING
#define STRINGIFY_INNER(x) #x
#define STRINGIFY(x) STRINGIFY_INNER(x)
#define GATEWAY "https://127.0.0.1:" STRINGIFY(TEST_PORT) "/"
#define SERVICE @TEST_SERVICE
#define ITEM_LABEL @"hku-oc synthetic test"
#else
#define GATEWAY "vpn2fa.hku.hk"
#define SERVICE @"hk.hku.vpn2fa.hku-oc"
#define ITEM_LABEL @"HKU VPN (hku-oc)"
#endif

static NSDictionary *query(void) {
    return @{ KEY(kSecClass): KEY(kSecClassGenericPassword),
              KEY(kSecAttrService): SERVICE };
}

static void check(OSStatus status) {
    if (status == errSecSuccess) return;
    NSString *msg = CFBridgingRelease(SecCopyErrorMessageString(status, NULL));
    errx(1, "钥匙串操作未完成（%d）%s。可用 hku-oc --manual 手动登录。",
         (int)status, msg.UTF8String ?: "");
}

static NSDictionary *loadLogin(void) {
    NSMutableDictionary *q = [query() mutableCopy];
    q[KEY(kSecReturnAttributes)] = @YES;
    q[KEY(kSecReturnData)] = @YES;
    q[KEY(kSecMatchLimit)] = KEY(kSecMatchLimitOne);
    CFTypeRef result = NULL;
    OSStatus status = SecItemCopyMatching((__bridge CFDictionaryRef)q, &result);
    if (status == errSecItemNotFound) return nil;
    check(status);
    return CFBridgingRelease(result);
}

static void ask(const char *prompt, char *buf, size_t len, int flags) {
    if (!readpassphrase(prompt, buf, len, RPP_REQUIRE_TTY | flags) || !buf[0])
        errx(1, "已取消。");
    if (strlen(buf) >= len - 1) errx(1, "输入过长。");
}

static NSDictionary *setup(void) {
    char user[320], pin[1024], repeat[1024];
    fprintf(stderr, "邮箱和 Portal PIN 将保存在这台 Mac 的登录钥匙串中。回车留空可取消。\n");
    ask("完整港大邮箱：", user, sizeof user, RPP_ECHO_ON);
    const char *at = strchr(user, '@');
    if (!at || at == user || !at[1] || strchr(at+1, '@') || strpbrk(user, " \t\r\n"))
        errx(1, "请输入完整港大邮箱。");
    ask("Portal PIN：", pin, sizeof pin, RPP_ECHO_OFF);
    ask("再输入一次 Portal PIN：", repeat, sizeof repeat, RPP_ECHO_OFF);
    if (strcmp(pin, repeat)) errx(1, "两次 PIN 不一致，未保存。");
    NSDictionary *login = @{ KEY(kSecAttrAccount): @(user),
                             KEY(kSecValueData): [NSData dataWithBytes:pin length:strlen(pin)] };
    memset_s(pin, sizeof pin, 0, sizeof pin);
    memset_s(repeat, sizeof repeat, 0, sizeof repeat);
    OSStatus status = SecItemUpdate((__bridge CFDictionaryRef)query(), (__bridge CFDictionaryRef)login);
    if (status == errSecItemNotFound) {
        NSMutableDictionary *newItem = [query() mutableCopy];
        [newItem addEntriesFromDictionary:login];
        newItem[KEY(kSecAttrLabel)] = ITEM_LABEL;
        status = SecItemAdd((__bridge CFDictionaryRef)newItem, NULL);
    }
    check(status);
    fprintf(stderr, "已保存。需要修改时运行 hku-oc --setup。\n");
    return login;
}

// Mirror progress and wait for the actual second-factor challenge. Never feed
// a code to a repeat password prompt. The relay has no access to the PIN pipe's
// read end, and never opens the Keychain.
static void sendAll(int fd, const void *data, size_t len) {
    const char *p = data;
    while (len) {
        ssize_t n = write(fd, p, len);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) exit(1);
        p += n;
        len -= n;
    }
}

static void relay(void) {
    char line[512], buf[8192];
    size_t used = 0;
    BOOL waiting = YES;
    struct pollfd input = {.fd = STDIN_FILENO, .events = POLLIN};
    for (;;) {
        if (waiting) {
            int rc = poll(&input, 1, 45000);
            if (rc < 0 && errno == EINTR) continue;
            if (rc <= 0) {
                fprintf(stderr, "\n未收到 Response 提示。可用 hku-oc --manual 手动登录。\n");
                close(STDOUT_FILENO);
                waiting = NO;
            }
        }
        ssize_t count = read(STDIN_FILENO, buf, sizeof buf);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) return;
        sendAll(STDERR_FILENO, buf, (size_t)count);
        if (!waiting) continue;
        for (ssize_t i = 0; i < count; i++) {
            if (buf[i] == '\n' || buf[i] == '\r') used = 0;
            else if (used < sizeof(line)-1) line[used++] = buf[i];
        }
        line[used] = 0;
        // Use a separate view so split prompts with trailing spaces stay intact.
        char view[sizeof line];
        memcpy(view, line, used + 1);
        char *p = view + strspn(view, " \t");
        size_t n = strlen(p);
        while (n && (p[n-1] == ' ' || p[n-1] == '\t')) p[--n] = 0;
        if (!n || (p[n-1] != ':' && (n < 3 || strcmp(p + n - 3, "：")))) continue;
        // A progress message can arrive in chunks. Only handle a waiting prompt.
        if (poll(&input, 1, 100) != 0) continue;
        if (!strcasecmp(p, "Response:") || !strcasecmp(p, "Response：")) {
            char otp[32] = {0};
            char *ok = readpassphrase(" Authenticator 验证码（输入隐藏）：", otp,
                                       sizeof otp, RPP_REQUIRE_TTY | RPP_ECHO_OFF);
            size_t len = strlen(otp);
            if (ok && (len == 6 || len == 8) && strspn(otp, "0123456789") == len) {
                sendAll(STDOUT_FILENO, otp, len);
                sendAll(STDOUT_FILENO, "\n", 1);
            } else {
                fprintf(stderr, "验证码为空或格式不正确，已取消。\n");
            }
            memset_s(otp, sizeof otp, 0, sizeof otp);
        } else if (!strcasecmp(p, "Password:") || !strcasecmp(p, "Password：")) {
            fprintf(stderr, "\n网关再次要求密码，已停止。请用 hku-oc --setup 核对邮箱和 PIN。\n");
        } else {
            fprintf(stderr, "\n遇到其他登录提示，请用 hku-oc --manual 手动登录。\n");
        }
        close(STDOUT_FILENO);
        waiting = NO;
        signal(SIGINT, SIG_IGN);
    }
}

static void supplyInput(NSData *pin) {
    if (!pin.length || pin.length >= 1024 || memchr(pin.bytes, '\n', pin.length) ||
        memchr(pin.bytes, '\r', pin.length) || memchr(pin.bytes, 0, pin.length))
        errx(1, "钥匙串记录无效，请运行 hku-oc --setup。");
    int prompts[2], answers[2];
    if (pipe(prompts) || pipe(answers)) err(1, "pipe");
    char path[PATH_MAX];
    uint32_t size = sizeof path;
    if (_NSGetExecutablePath(path, &size)) errx(1, "程序路径过长。");
    pid_t child = fork();
    if (child < 0) err(1, "fork");
    if (child == 0) {
        close(prompts[1]);
        close(answers[0]);
        if (dup2(prompts[0], STDIN_FILENO) < 0 || dup2(answers[1], STDOUT_FILENO) < 0)
            _exit(1);
        close(prompts[0]);
        close(answers[1]);
        execl(path, path, "--relay", (char *)NULL);
        _exit(1);
    }
    close(prompts[0]);
    sendAll(answers[1], pin.bytes, pin.length);
    sendAll(answers[1], "\n", 1);
    close(answers[1]);
    if (dup2(answers[0], STDIN_FILENO) < 0 || dup2(prompts[1], STDERR_FILENO) < 0)
        err(1, "dup2");
    close(answers[0]);
    close(prompts[1]);
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
#ifdef HKU_OC_TESTING
        if (![SERVICE hasPrefix:@"local.hku-oc.test."]) errx(2, "Invalid test service");
#endif
        struct rlimit zero = {0,0};
        setrlimit(RLIMIT_CORE, &zero);
        if (argc == 2 && !strcmp(argv[1], "--relay")) {
            if (isatty(STDIN_FILENO) || isatty(STDOUT_FILENO)) return 2;
            relay();
            return 0;
        }
        if (argc == 2 && !strcmp(argv[1], "--forget")) {
            OSStatus status = SecItemDelete((__bridge CFDictionaryRef)query());
            if (status != errSecItemNotFound) check(status);
            fprintf(stderr, "hku-oc 的本机钥匙串记录已清除。\n");
            return 0;
        }
        if (argc == 2 && !strcmp(argv[1], "--setup")) {
            setup();
            return 0;
        }
        BOOL manual = argc == 2 && !strcmp(argv[1], "--manual");
        if (argc != 1 && !manual) errx(2, "用法：hku-oc [--setup | --manual | --forget]");
#ifndef HKU_OC_TESTING
        // Use the tunnel script installed next to this executable. Ignore any
        // inherited path and let the shell expand it as a single argument.
        char executable[PATH_MAX];
        uint32_t size = sizeof executable;
        if (_NSGetExecutablePath(executable, &size)) errx(1, "程序路径过长。");
        NSString *dir = [[@(executable) stringByResolvingSymlinksInPath] stringByDeletingLastPathComponent];
        const char *tunnel = [dir stringByAppendingPathComponent:@"tunnel"].fileSystemRepresentation;
        if (access(tunnel, X_OK) || setenv("HKU_OC_TUNNEL", tunnel, 1))
            err(1, "无法加载 hku-oc 的 tunnel 脚本，请重新安装");
#endif
        const char *args[20] = {
            OC_CLIENT, "--timestamp", "--protocol=anyconnect", "--no-proxy", "--no-dtls",
#ifdef HKU_OC_TESTING
            "--cookieonly", "--no-system-trust", "--cafile=" TEST_CAFILE
#else
            "--script-tun", ("--script=exec \"$HKU_OC_TUNNEL\" " OC_PROXY)
#endif
        };
        int i = 0;
        while (args[i]) i++;
        NSString *account = nil;
        if (!manual) {
            if (!isatty(STDIN_FILENO) || !isatty(STDERR_FILENO))
                errx(1, "请在交互终端中运行 hku-oc。");
            NSDictionary *login = loadLogin() ?: setup();
            account = login[KEY(kSecAttrAccount)];
            if (!account.length) errx(1, "邮箱为空，请运行 hku-oc --setup。");
            supplyInput(login[KEY(kSecValueData)]);
            args[i++] = "--user";
            args[i++] = account.UTF8String;
            args[i++] = "--passwd-on-stdin";
            args[i++] = "--non-inter";
        }
        args[i++] = GATEWAY;
        args[i] = NULL;
        execv(OC_CLIENT, (char *const *)args);
        err(1, "openconnect");
    }
}
