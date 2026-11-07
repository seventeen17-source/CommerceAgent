package com.seventeen17.commerceagent.auth;

import com.seventeen17.commerceagent.common.error.BusinessException;
import com.seventeen17.commerceagent.common.error.ErrorCode;
import com.seventeen17.commerceagent.security.JwtProperties;
import com.seventeen17.commerceagent.user.User;
import com.seventeen17.commerceagent.user.UserRepository;
import com.seventeen17.commerceagent.user.UserStatus;
import jakarta.validation.Valid;
import java.time.Instant;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.oauth2.jwt.JwtClaimsSet;
import org.springframework.security.oauth2.jwt.JwtEncoder;
import org.springframework.security.oauth2.jwt.JwtEncoderParameters;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * T096: the local login endpoint — the first (and only) anonymous surface in this service.
 *
 * <p>What it is: username + password → verify a BCrypt hash on the authoritative `commerce.users` row
 * → issue the same HS256 JWT the dev fixture issuer produced. Nothing downstream changes: the role is
 * still read from the database per request, ownership is still derived from the token subject.
 *
 * <p>What it deliberately is not: no registration, no password reset, no lockout or rate limiting, no
 * MFA, no sessions, no refresh tokens. In a real deployment the credential is owned by an external
 * identity provider ({@link JwtProperties}); this endpoint exists so the product surface can have a
 * login page instead of a "paste a token" box, and the demo credentials are seeded by the fixture
 * loader.
 *
 * <p>Failure handling is uniform by design: unknown user, wrong password and disabled account all
 * return the same 401 with the same message, and the unknown-user path still performs a hash
 * comparison so the shapes of the two paths do not differ much in time. A login endpoint that answers
 * "no such user" is a username oracle.
 */
@RestController
@RequestMapping("/api/v1/auth")
public class AuthController {

    private static final Logger log = LoggerFactory.getLogger(AuthController.class);

    /** One message for every rejection: the client cannot tell *why* it failed, on purpose. */
    private static final String REJECTED = "Username or password is incorrect";

    /**
     * Compared against when the username does not exist, so the failure path costs one BCrypt
     * verification instead of returning immediately.
     */
    private static final String TIMING_EQUALIZER_HASH = new BCryptPasswordEncoder().encode("not-a-real-password");

    private final UserRepository users;
    private final PasswordEncoder passwordEncoder;
    private final JwtEncoder encoder;
    private final JwtProperties properties;

    public AuthController(
            UserRepository users, PasswordEncoder passwordEncoder, JwtEncoder encoder, JwtProperties properties) {
        this.users = users;
        this.passwordEncoder = passwordEncoder;
        this.encoder = encoder;
        this.properties = properties;
    }

    @PostMapping("/login")
    public LoginResponse login(@Valid @RequestBody LoginRequest request) {
        User user = users.findByUsername(request.username()).orElse(null);

        if (user == null || user.getPasswordHash() == null) {
            passwordEncoder.matches(request.password(), TIMING_EQUALIZER_HASH);
            log.warn("login rejected reason=no-usable-credential username={}", request.username());
            throw new BusinessException(ErrorCode.AUTH_REQUIRED, REJECTED);
        }

        if (!passwordEncoder.matches(request.password(), user.getPasswordHash())) {
            log.warn("login rejected reason=bad-password username={}", request.username());
            throw new BusinessException(ErrorCode.AUTH_REQUIRED, REJECTED);
        }

        if (user.getStatus() != UserStatus.ACTIVE) {
            log.warn("login rejected reason=inactive username={} status={}", request.username(), user.getStatus());
            throw new BusinessException(ErrorCode.AUTH_REQUIRED, REJECTED);
        }

        Instant now = Instant.now();
        Instant expiresAt = now.plus(properties.ttl());
        JwtClaimsSet claims = JwtClaimsSet.builder()
                .issuer(properties.issuer())
                .subject(user.getId())
                .issuedAt(now)
                .expiresAt(expiresAt)
                .build();
        String token = encoder.encode(JwtEncoderParameters.from(claims)).getTokenValue();

        log.info("login accepted userId={} role={}", user.getId(), user.getRole());
        return new LoginResponse(token, user.getId(), user.getRole().name(), expiresAt);
    }
}
