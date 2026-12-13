package com.diagramio.domain.auth;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.inOrder;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.diagramio.domain.TransactionRunner;
import com.diagramio.domain.exception.ConflictException;
import com.diagramio.domain.exception.UnauthorizedException;
import com.diagramio.domain.user.User;
import com.diagramio.domain.user.UserRepository;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.function.Supplier;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.mockito.InOrder;

class AuthServiceTest {

    private static final Instant NOW = Instant.parse("2026-10-22T10:00:00Z");
    private static final UUID GENERATED_ID = UUID.fromString("01900000-0000-7000-8000-000000000001");
    private static final User USER = new User(UUID.randomUUID(), "uet", "uet@gmail.com", "hashed:secret",
            NOW.minus(Duration.ofDays(30)));

    private UserRepository userRepository;
    private RefreshTokenRepository refreshTokenRepository;
    private AuthService authService;

    // Runner giả: chạy thẳng khối code, đồng thời ghi lại để kiểm tra transaction được dùng đúng chỗ
    private int transactionsStarted;
    private boolean insideTransaction;
    private final List<Boolean> refreshTokenWritesInsideTransaction = new ArrayList<>();
    private final TransactionRunner recordingTransaction = new TransactionRunner() {
        @Override
        public <T> T inTransaction(Supplier<T> work) {
            transactionsStarted++;
            insideTransaction = true;
            try {
                return work.get();
            } finally {
                insideTransaction = false;
            }
        }
    };

    @BeforeEach
    void setUp() {
        userRepository = mock(UserRepository.class);
        refreshTokenRepository = mock(RefreshTokenRepository.class);
        PasswordHasher passwordHasher = new PasswordHasher() {
            @Override
            public String hash(String rawPassword) {
                return "hashed:" + rawPassword;
            }

            @Override
            public boolean matches(String rawPassword, String passwordHash) {
                return passwordHash.equals("hashed:" + rawPassword);
            }
        };
        TokenIssuer tokenIssuer = user -> "access-for-" + user.username();
        authService = new AuthService(userRepository, refreshTokenRepository, passwordHasher, tokenIssuer,
                recordingTransaction, Duration.ofDays(7), Clock.fixed(NOW, ZoneOffset.UTC), () -> GENERATED_ID);

        when(userRepository.save(any())).thenAnswer(inv -> inv.getArgument(0));
        when(refreshTokenRepository.save(any())).thenAnswer(inv -> {
            refreshTokenWritesInsideTransaction.add(insideTransaction);
            return inv.getArgument(0);
        });
    }

    // ---- register ----

    @Test
    void registerHashesPasswordAndNormalizesEmail() {
        User created = authService.register("minh", "  Minh@Gmail.COM ", "secret123");

        assertThat(created.id()).isEqualTo(GENERATED_ID);
        assertThat(created.email()).isEqualTo("minh@gmail.com");
        assertThat(created.passwordHash()).isEqualTo("hashed:secret123");
        assertThat(created.createdAt()).isEqualTo(NOW);
    }

    @Test
    void registerRejectsDuplicateEmail() {
        when(userRepository.existsByEmail("uet@gmail.com")).thenReturn(true);

        assertThatThrownBy(() -> authService.register("other", "uet@gmail.com", "secret123"))
                .isInstanceOf(ConflictException.class);
        verify(userRepository, never()).save(any());
    }

    @Test
    void registerRejectsDuplicateUsername() {
        when(userRepository.existsByUsername("uet")).thenReturn(true);

        assertThatThrownBy(() -> authService.register("uet", "new@gmail.com", "secret123"))
                .isInstanceOf(ConflictException.class);
    }

    // ---- login ----

    @Test
    void loginReturnsTokensAndStoresOnlyHashOfRefreshToken() {
        when(userRepository.findByEmail("uet@gmail.com")).thenReturn(Optional.of(USER));

        AuthTokens tokens = authService.login("UET@gmail.com", "secret");

        assertThat(tokens.accessToken()).isEqualTo("access-for-uet");
        ArgumentCaptor<RefreshToken> saved = ArgumentCaptor.forClass(RefreshToken.class);
        verify(refreshTokenRepository).save(saved.capture());
        assertThat(saved.getValue().tokenHash())
                .isNotEqualTo(tokens.refreshToken())
                .isEqualTo(AuthService.hash(tokens.refreshToken()));
        assertThat(saved.getValue().userId()).isEqualTo(USER.id());
        assertThat(saved.getValue().expiresAt()).isEqualTo(NOW.plus(Duration.ofDays(7)));
        assertThat(saved.getValue().revoked()).isFalse();
    }

    @Test
    void loginRejectsWrongPassword() {
        when(userRepository.findByEmail("uet@gmail.com")).thenReturn(Optional.of(USER));

        assertThatThrownBy(() -> authService.login("uet@gmail.com", "wrong"))
                .isInstanceOf(UnauthorizedException.class);
        verify(refreshTokenRepository, never()).save(any());
    }

    @Test
    void loginRejectsUnknownEmail() {
        when(userRepository.findByEmail(any())).thenReturn(Optional.empty());

        assertThatThrownBy(() -> authService.login("nobody@gmail.com", "secret"))
                .isInstanceOf(UnauthorizedException.class);
    }

    // ---- refresh ----

    @Test
    void refreshRevokesOldTokenAndSavesReplacementInsideOneTransaction() {
        RefreshToken stored = storedToken("old-token", NOW.plusSeconds(60), false);
        when(refreshTokenRepository.revokeIfActive(stored.tokenHash(), NOW)).thenAnswer(inv -> {
            refreshTokenWritesInsideTransaction.add(insideTransaction);
            return 1;
        });
        when(userRepository.findById(USER.id())).thenReturn(Optional.of(USER));

        AuthTokens tokens = authService.refresh("old-token");

        assertThat(tokens.accessToken()).isEqualTo("access-for-uet");
        assertThat(tokens.refreshToken()).isNotEqualTo("old-token");
        ArgumentCaptor<RefreshToken> saved = ArgumentCaptor.forClass(RefreshToken.class);
        InOrder writes = inOrder(refreshTokenRepository);
        writes.verify(refreshTokenRepository).revokeIfActive(stored.tokenHash(), NOW);
        writes.verify(refreshTokenRepository).save(saved.capture());
        assertThat(saved.getValue().tokenHash()).isEqualTo(AuthService.hash(tokens.refreshToken()));
        assertThat(saved.getValue().revoked()).isFalse();
        assertThat(transactionsStarted).isEqualTo(1);
        assertThat(refreshTokenWritesInsideTransaction).containsExactly(true, true);
    }

    @Test
    void loginDoesNotNeedTransaction() {
        when(userRepository.findByEmail("uet@gmail.com")).thenReturn(Optional.of(USER));

        authService.login("uet@gmail.com", "secret");

        assertThat(transactionsStarted).isZero(); // chỉ ghi một lần
    }

    @Test
    void refreshRejectsTokenWhenNoRowIsRevoked() {
        String tokenHash = AuthService.hash("old-token");
        when(refreshTokenRepository.revokeIfActive(tokenHash, NOW)).thenReturn(0);

        assertThatThrownBy(() -> authService.refresh("old-token"))
                .isInstanceOf(UnauthorizedException.class);
        verify(refreshTokenRepository).revokeIfActive(tokenHash, NOW);
        verify(refreshTokenRepository, never()).findByTokenHash(any());
        verify(refreshTokenRepository, never()).save(any());
    }

    // ---- logout ----

    @Test
    void logoutRevokesOwnToken() {
        RefreshToken stored = storedToken("my-token", NOW.plusSeconds(60), false);

        authService.logout(USER.id(), "my-token");

        ArgumentCaptor<RefreshToken> saved = ArgumentCaptor.forClass(RefreshToken.class);
        verify(refreshTokenRepository).save(saved.capture());
        assertThat(saved.getValue().id()).isEqualTo(stored.id());
        assertThat(saved.getValue().revoked()).isTrue();
    }

    @Test
    void logoutIgnoresTokenOfAnotherUser() {
        storedToken("my-token", NOW.plusSeconds(60), false);

        authService.logout(UUID.randomUUID(), "my-token");

        verify(refreshTokenRepository, never()).save(any());
    }

    @Test
    void logoutWithUnknownTokenDoesNothing() {
        when(refreshTokenRepository.findByTokenHash(any())).thenReturn(Optional.empty());

        authService.logout(USER.id(), "made-up");

        verify(refreshTokenRepository, never()).save(any());
    }

    private RefreshToken storedToken(String rawToken, Instant expiresAt, boolean revoked) {
        RefreshToken token = new RefreshToken(UUID.randomUUID(), USER.id(), AuthService.hash(rawToken),
                expiresAt, revoked);
        when(refreshTokenRepository.findByTokenHash(AuthService.hash(rawToken))).thenReturn(Optional.of(token));
        return token;
    }
}
