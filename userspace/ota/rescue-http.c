// SPDX-License-Identifier: GPL-2.0-only
// Fixed LAN1 recovery. No document root, shell interpolation or client paths.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <unistd.h>

#define HOST "192.168.71.1"
#define UPLOAD "/tmp/firmware.bin"
#define LIMIT (20 * 1024 * 1024)

static int send_all(int fd, const char *data, size_t len)
{
	while (len) {
		ssize_t n = send(fd, data, len, MSG_NOSIGNAL);
		if (n < 0 && errno == EINTR)
			continue;
		if (n <= 0)
			return -1;
		data += n;
		len -= n;
	}
	return 0;
}

static bool reply(int fd, const char *status, const char *body, bool html)
{
	char hdr[512];
	int n = snprintf(
		hdr, sizeof(hdr),
		"HTTP/1.1 %s\r\nContent-Length: %zu\r\nContent-Type: text/%s; charset=utf-8\r\n"
		"Cache-Control: no-store\r\nX-Frame-Options: DENY\r\nX-Content-Type-Options: "
		"nosniff\r\n"
		"Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; "
		"style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'\r\n"
		"Connection: close\r\n\r\n",
		status, strlen(body), html ? "html" : "plain");
	if (n > 0 && n < (int)sizeof(hdr) && !send_all(fd, hdr, n))
		send_all(fd, body, strlen(body));
	return false;
}

static bool upload(FILE *in, size_t len)
{
	char buf[32768];
	int fd = open(UPLOAD, O_WRONLY | O_NOFOLLOW | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
	if (fd < 0)
		return false;
	while (len) {
		size_t want = len > sizeof(buf) ? sizeof(buf) : len;
		if (fread(buf, 1, want, in) != want || write(fd, buf, want) != (ssize_t)want)
			break;
		len -= want;
	}
	return close(fd) == 0 && !len;
}

static int apply(const char *op)
{
	int status;
	pid_t pid = fork();
	if (pid < 0)
		return -1;
	if (pid == 0) {
		execl("/bin/sh", "sh", "/recover", op, (char *)NULL);
		_exit(127);
	}
	while (waitpid(pid, &status, 0) < 0)
		if (errno != EINTR)
			return -1;
	return WIFEXITED(status) ? WEXITSTATUS(status) : -1;
}

// A custom header prevents simple cross-origin form submissions. Do not
// enable CORS. Only firmware signed for the embedded key can be installed.
static bool request(int fd, FILE *in, const char *page)
{
	char line[2048];
	bool host = false, header = false, binary = false, expect = false;
	long len = -1;
	const char *op;
	if (!fgets(line, sizeof(line), in))
		return false;
	if (!strcmp(line, "GET / HTTP/1.1\r\n"))
		op = NULL;
	else if (!strcmp(line, "POST /install HTTP/1.1\r\n"))
		op = "install";
	else if (!strcmp(line, "POST /retry HTTP/1.1\r\n"))
		op = "retry";
	else
		return reply(fd, "404 Not Found", "请求路径无效", false);

	for (int count = 0;; count++) {
		if (count >= 64 || !fgets(line, sizeof(line), in))
			return false;
		char *end = strstr(line, "\r\n");
		if (!end)
			return false;
		*end = 0;
		if (!*line)
			break;
		char *value = strchr(line, ':');
		if (!value)
			return false;
		*value++ = 0;
		while (*value == ' ' || *value == '\t')
			value++;
		if (!strcasecmp(line, "Host")) {
			if (host || (strcmp(value, HOST) && strcmp(value, HOST ":80")))
				return false;
			host = true;
		} else if (!strcasecmp(line, "Origin")) {
			if (strcmp(value, "http://" HOST))
				return false;
		} else if (!strcasecmp(line, "Content-Length")) {
			if (len >= 0 || !*value || strspn(value, "0123456789") != strlen(value))
				return false;
			len = strtol(value, NULL, 10);
		} else if (!strcasecmp(line, "Transfer-Encoding"))
			return false;
		else if (!strcasecmp(line, "X-SR7100-Rescue"))
			header = !strcmp(value, "1");
		else if (!strcasecmp(line, "Content-Type"))
			binary = !strcasecmp(value, "application/octet-stream");
		else if (!strcasecmp(line, "Expect"))
			expect = !strcasecmp(value, "100-continue");
	}
	if (!host)
		return false;
	if (!op)
		return reply(fd, "200 OK", page, true);
	if (!header)
		return reply(fd, "403 Forbidden", "请从救援页面提交", false);
	if (len > LIMIT)
		return reply(fd, "413 Content Too Large", "固件超过 20 MiB", false);
	if (!strcmp(op, "install")) {
		if (!binary || len <= 0)
			return reply(fd, "400 Bad Request", "请选择升级包", false);
		if (expect)
			send_all(fd, "HTTP/1.1 100 Continue\r\n\r\n", 25);
		if (!upload(in, len)) {
			unlink(UPLOAD);
			return reply(fd, "400 Bad Request", "上传中断，请重新选择文件", false);
		}
	} else if (len > 0)
		return false;
	int rc = apply(op);
	unlink(UPLOAD);
	if (rc == 10)
		return reply(fd, "503 Unavailable",
			     "无法访问原有 Plugin 或配置，已停止。请勿格式化。", false);
	if (rc == 11)
		return reply(fd, "409 Conflict", "现有系统不完整，请上传签名固件。", false);
	if (rc)
		return reply(fd, "422 Unprocessable Content",
			     "安装未完成。请检查签名、固件版本和可用空间，再重新上传。", false);
	reply(fd, "200 OK", "校验通过，设备即将重启。请等待几分钟后访问原来的管理地址。", false);
	return true;
}

int main(void)
{
	static char page[16384];
	FILE *fp = fopen("/index.html", "r");
	if (!fp || !fread(page, 1, sizeof(page) - 1, fp) || !feof(fp))
		return 1;
	fclose(fp);
	int s = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
	int one = 1;
	struct sockaddr_in addr = { .sin_family = AF_INET, .sin_port = htons(80) };
	inet_pton(AF_INET, HOST, &addr.sin_addr);
	if (s < 0 || setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one)) ||
	    setsockopt(s, SOL_SOCKET, SO_BINDTODEVICE, "lan1", sizeof("lan1")) ||
	    bind(s, (struct sockaddr *)&addr, sizeof(addr)) || listen(s, 4)) {
		perror("LAN1 listener");
		return 1;
	}
	for (;;) {
		int fd = accept4(s, NULL, NULL, SOCK_CLOEXEC);
		if (fd < 0) {
			if (errno == EINTR)
				continue;
			return 1;
		}
		struct timeval timeout = { .tv_sec = 10 };
		setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
		setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
		FILE *in = fdopen(fd, "r");
		if (!in) {
			close(fd);
			continue;
		}
		bool reboot = request(fd, in, page);
		fclose(in);
		if (reboot)
			return 0;
	}
}
