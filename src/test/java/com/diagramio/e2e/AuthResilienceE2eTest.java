package com.diagramio.e2e;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import org.junit.jupiter.api.Test;
import org.springframework.test.context.TestPropertySource;

/**
 * E2E kiểm tra Resilience của cụm auth (A5):
 * rate limit theo IP/principal (429 + Retry-After) và Bulkhead BCrypt bằng Semaphore (503 + Retry-After).
 */
@TestPropertySource(locations = "classpath:/jwt-test.properties", properties = {
        "app.rate-limit.auth.enabled=true",
        "app.rate-limit.auth.window-seconds=60",
        "app.rate-limit.auth.login.ip-limit=30",
        "app.rate-limit.auth.login.principal-limit=3",
        "app.rate-limit.auth.register.ip-limit=20",
        "app.rate-limit.auth.register.principal-limit=2",
        "app.rate-limit.auth.refresh.ip-limit=3",
        "app.rate-limit.auth.refresh.principal-limit=10",
        "app.security.bcrypt.max-concurrency=1",
        "app.security.bcrypt.acquire-timeout-ms=5",
        "app.security.bcrypt.retry-after-seconds=2"
})
class AuthResilienceE2eTest extends E2eTestBase {

    @Test
    void loginUnderLimitSucceedsAndExceedingPrincipalLimitReturns429WithRetryAfter() {
        String user = "rl" + uniq();
        String email = user + "@e2e.test";
        assertStatus(register(user, email, PASSWORD), 201);

        for (int i = 0; i < 3; i++) {
            assertStatus(login(email, PASSWORD), 200);
        }

        Res limited = login(email, PASSWORD);
        assertError(limited, 429);
        assertRetryAfterAtLeast(limited, 1L);
    }

    @Test
    void registerExceedingPrincipalLimitReturns429WithRetryAfter() {
        String email = "reg" + uniq() + "@e2e.test";

        assertStatus(register("r1" + uniq(), email, PASSWORD), 201);
        assertError(register("r2" + uniq(), email, PASSWORD), 409);

        Res limited = register("r3" + uniq(), email, PASSWORD);
        assertError(limited, 429);
        assertRetryAfterAtLeast(limited, 1L);
    }

    @Test
    void refreshExceedingIpLimitReturns429WithRetryAfter() {
        for (int i = 0; i < 3; i++) {
            Res res = post(API + "/auth/refresh-token")
                    .json(obj("refreshToken", "unknown-token-" + i + "-" + uniq()))
                    .send();
            assertError(res, 401);
        }

        Res limited = post(API + "/auth/refresh-token")
                .json(obj("refreshToken", "unknown-token-overflow-" + uniq()))
                .send();
        assertError(limited, 429);
        assertRetryAfterAtLeast(limited, 1L);
    }

    @Test
    void concurrentLoginsWhenBulkheadSaturatedReturn503WithRetryAfterAndRecover() throws Exception {
        List<String> emails = new ArrayList<>();
        for (int i = 0; i < 6; i++) {
            String u = "bh" + i + uniq();
            String email = u + "@e2e.test";
            assertStatus(register(u, email, PASSWORD), 201);
            emails.add(email);
        }

        List<Res> results = concurrently(emails.stream()
                .map(email -> (Callable<Res>) () -> login(email, PASSWORD))
                .toList());

        long succeeded = results.stream().filter(r -> r.status() == 200).count();
        List<Res> busyResponses = results.stream().filter(r -> r.status() == 503).toList();

        assertThat(succeeded).isGreaterThanOrEqualTo(1L);
        assertThat(busyResponses).isNotEmpty();
        assertThat(succeeded + busyResponses.size()).isEqualTo(emails.size());
        for (Res busy : busyResponses) {
            assertError(busy, 503);
            assertThat(busy.header("Retry-After")).isEqualTo("2");
        }

        // Sau khi bulkhead rảnh, login hợp lệ dưới ngưỡng vẫn thành công
        assertStatus(login(emails.getFirst(), PASSWORD), 200);
    }

    private static void assertRetryAfterAtLeast(Res res, long minSeconds) {
        String header = res.header("Retry-After");
        assertThat(header).as("Retry-After header must be present").isNotBlank();
        assertThat(Long.parseLong(header)).isGreaterThanOrEqualTo(minSeconds);
    }

    private static List<Res> concurrently(List<Callable<Res>> tasks) throws Exception {
        ExecutorService pool = Executors.newFixedThreadPool(tasks.size());
        CountDownLatch start = new CountDownLatch(1);
        List<Future<Res>> futures = new ArrayList<>();
        for (Callable<Res> task : tasks) {
            futures.add(pool.submit(() -> {
                start.await();
                return task.call();
            }));
        }
        start.countDown();
        List<Res> out = new ArrayList<>();
        for (Future<Res> f : futures) {
            out.add(f.get());
        }
        pool.shutdown();
        return out;
    }
}
