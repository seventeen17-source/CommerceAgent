package com.seventeen17.commerceagent.auth;

import jakarta.validation.constraints.NotBlank;

/** T096 login request. Field names are the wire contract (see commerce-api.openapi.yaml). */
public record LoginRequest(
        @NotBlank String username, @NotBlank String password) {}
