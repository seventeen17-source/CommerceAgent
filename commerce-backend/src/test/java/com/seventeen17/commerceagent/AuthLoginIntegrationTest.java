package com.seventeen17.commerceagent;

import static org.hamcrest.Matchers.containsString;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.seventeen17.commerceagent.user.User;
import com.seventeen17.commerceagent.user.UserRepository;
import com.seventeen17.commerceagent.user.UserRole;
import com.seventeen17.commerceagent.user.UserStatus;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

/**
 * T096 executable contract for the local login endpoint.
 *
 * <p>What this class is here to prove, in order of how much it would hurt to get wrong:
 *
 * <ol>
 *   <li>the endpoint is genuinely anonymous (a successful login happens with no token at all), and the
 *       token it returns is accepted by the rest of the API — otherwise the login page would hand out
 *       a string that authorizes nothing;
 *   <li>every rejection is indistinguishable: unknown username, wrong password, no stored credential and
 *       a disabled account return the same {@code errorCode} and the same message, so the endpoint
 *       cannot be used to enumerate accounts;
 *   <li>a principal with no credential hash cannot log in at all (the fail-closed case that makes an
 *       externally provisioned user safe by default).
 * </ol>
 */
@ActiveProfiles("test")
@Import(TestcontainersConfiguration.class)
@SpringBootTest
@AutoConfigureMockMvc
class AuthLoginIntegrationTest {

    private static final String USER_ID = "t096-customer";
    private static final String USERNAME = "t096-customer";
    private static final String PASSWORD = "correct-horse-battery-staple";
    private static final String REJECTED_MESSAGE = "Username or password is incorrect";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private UserRepository userRepository;

    @AfterEach
    void removeSeededUser() {
        userRepository.findById(USER_ID).ifPresent(userRepository::delete);
    }

    private void seedUser(UserStatus status, String passwordHash) {
        User user = User.create(USER_ID, USERNAME, UserRole.CUSTOMER, passwordHash);
        user.setStatus(status);
        userRepository.saveAndFlush(user);
    }

    private static String body(String username, String password) {
        return "{\"username\":\"%s\",\"password\":\"%s\"}".formatted(username, password);
    }

    @Test
    void loginWithoutATokenReturnsATokenTheRestOfTheApiAccepts() throws Exception {
        seedUser(UserStatus.ACTIVE, new BCryptPasswordEncoder().encode(PASSWORD));

        MvcResult login = mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body(USERNAME, PASSWORD)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.userId").value(USER_ID))
                .andExpect(jsonPath("$.role").value("CUSTOMER"))
                .andExpect(jsonPath("$.expiresAt").isNotEmpty())
                .andExpect(jsonPath("$.token").isNotEmpty())
                .andReturn();

        String token = com.jayway.jsonpath.JsonPath.read(login.getResponse().getContentAsString(), "$.token");

        // The point of the login endpoint: the issued token has to work against the authoritative API,
        // which reads the role from the database rather than from the token.
        mockMvc.perform(get("/api/v1/me").header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(content().string(containsString(USER_ID)));
    }

    @Test
    void unknownUsernameWrongPasswordMissingCredentialAndDisabledAccountAreIndistinguishable() throws Exception {
        seedUser(UserStatus.ACTIVE, new BCryptPasswordEncoder().encode(PASSWORD));

        mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body(USERNAME, "not-the-password")))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.errorCode").value("AUTH_REQUIRED"))
                .andExpect(jsonPath("$.message").value(REJECTED_MESSAGE))
                .andExpect(jsonPath("$.retryable").value(false));

        mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body("t096-nobody", PASSWORD)))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.errorCode").value("AUTH_REQUIRED"))
                .andExpect(jsonPath("$.message").value(REJECTED_MESSAGE));

        // A principal provisioned elsewhere (no hash here) fails closed rather than with a default.
        userRepository.findById(USER_ID).ifPresent(user -> {
            user.setPasswordHash(null);
            userRepository.saveAndFlush(user);
        });
        mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body(USERNAME, PASSWORD)))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.errorCode").value("AUTH_REQUIRED"))
                .andExpect(jsonPath("$.message").value(REJECTED_MESSAGE));

        seedUser(UserStatus.DISABLED, new BCryptPasswordEncoder().encode(PASSWORD));
        mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body(USERNAME, PASSWORD)))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.errorCode").value("AUTH_REQUIRED"))
                .andExpect(jsonPath("$.message").value(REJECTED_MESSAGE));
    }

    @Test
    void blankCredentialsAreRejectedAsAParameterProblemNotAsACredentialCheck() throws Exception {
        mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"username\":\"\",\"password\":\"\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.errorCode").value("INVALID_PARAMETER"));
    }
}
