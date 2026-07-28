package com.wego.wego_backend.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import lombok.Getter;
import lombok.Setter;

@Getter
@Setter
public class UpdateLanguageRequest {

    @NotBlank
    @Pattern(regexp = "en|vi", message = "Language must be 'en' or 'vi'")
    private String language;
}
