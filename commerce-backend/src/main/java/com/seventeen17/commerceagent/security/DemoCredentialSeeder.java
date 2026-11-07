package com.seventeen17.commerceagent.security;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.context.annotation.Profile;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.stereotype.Component;

/**
 * T096: gives the locally seeded principals a demo password so the login page has something real to
 * authenticate against.
 *
 * <p>Scope, on purpose:
 *
 * <ul>
 *   <li>{@code dev} / {@code eval} only. Nothing here runs in a production profile, and no password is
 *       ever written by a migration -- the demo credential is a local convenience, not a product
 *       feature.
 *   <li>It only fills rows where {@code password_hash IS NULL}, so it never overwrites a credential
 *       someone set deliberately, and a principal provisioned by an external IdP stays credential-less
 *       (and therefore unable to use the password endpoint) rather than being given a known password.
 *   <li>Runs last, after the dev fixture initializer has created the users.
 * </ul>
 *
 * <p>{@link #DEMO_PASSWORD} is not a secret: it is printed to the local log and shown on the login page.
 * It exists so that "log in as customer-001" is a thing a person can do on their own machine.
 */
@Component
@Profile({"dev", "eval"})
@Order(Ordered.LOWEST_PRECEDENCE)
public class DemoCredentialSeeder implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(DemoCredentialSeeder.class);

    /** Documented local credential for every fixture-seeded principal. */
    public static final String DEMO_PASSWORD = "demo1234";

    private final JdbcTemplate jdbcTemplate;

    public DemoCredentialSeeder(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public void run(ApplicationArguments args) {
        String hash = new BCryptPasswordEncoder().encode(DEMO_PASSWORD);
        int seeded =
                jdbcTemplate.update("UPDATE commerce.users SET password_hash = ? WHERE password_hash IS NULL", hash);
        if (seeded > 0) {
            log.info("seeded {} demo login credential(s); local demo password is '{}'", seeded, DEMO_PASSWORD);
        }
    }
}
