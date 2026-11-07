package com.seventeen17.commerceagent.auth;

import java.time.Instant;

/**
 * T096 login response.
 *
 * <p>The role is returned for the client's *navigation* only. Authorization keeps reading the role from
 * the database on every request (`CommerceJwtAuthenticationConverter`), so a stale or forged role here
 * buys nothing: the token carries only the subject.
 */
public record LoginResponse(String token, String userId, String role, Instant expiresAt) {}
