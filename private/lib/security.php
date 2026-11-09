<?php
/**
 * Security headers and helpers for PAQ
 *
 * This file provides security-related functionality including:
 * - Security headers for HTTP responses
 * - Input validation helpers
 * - Output escaping helpers
 */

declare(strict_types=1);

/**
 * Add security headers to the HTTP response.
 *
 * This function should be called early in every PHP entry point (api.php, admin.php, report.php, etc.)
 * to ensure consistent security headers across all responses.
 *
 * @param bool $isApi Whether this is a JSON API response (vs HTML page)
 * @param bool $isAdmin Whether this is an admin area page
 */
function paq_security_headers(bool $isApi = false, bool $isAdmin = false): void
{
    // Always prevent MIME type sniffing
    header('X-Content-Type-Options: nosniff');

    // Prevent clickjacking
    // Admin pages: DENY (should not be embedded at all)
    // API and regular pages: SAMEORIGIN (can be embedded in same origin)
    if ($isAdmin) {
        header('X-Frame-Options: DENY');
    } else {
        header('X-Frame-Options: SAMEORIGIN');
    }

    // Enable XSS protection (modern browsers ignore this in favor of CSP, but kept for compatibility)
    header('X-XSS-Protection: 1; mode=block');

    // Referrer policy
    // Admin pages: no-referrer (don't leak admin URLs)
    // Other pages: strict-origin-when-cross-origin (default for most use cases)
    if ($isAdmin) {
        header('Referrer-Policy: no-referrer');
    } else {
        header('Referrer-Policy: strict-origin-when-cross-origin');
    }

    // Content Security Policy
    // This is the most important security header for preventing XSS
    // We need different policies for API vs HTML pages
    if ($isApi) {
        // API responses are JSON - very restrictive
        header("Content-Security-Policy: default-src 'none'; frame-ancestors 'self'");
    } else {
        // HTML pages need more permissive policies
        // Allow inline scripts and styles (for now - ideally these should be hashed or nonced)
        // Allow audio playback from self
        // Allow connecting to self for API calls
        $csp = "default-src 'self';";
        $csp .= "script-src 'self' 'unsafe-inline';";  // TODO: Remove 'unsafe-inline' and use nonces
        $csp .= "style-src 'self' 'unsafe-inline';";    // TODO: Remove 'unsafe-inline' and use hashes
        $csp .= "img-src 'self' data:;";                 // Allow data URIs for images
        $csp .= "media-src 'self';";                    // Allow audio/video from self
        $csp .= "connect-src 'self';";                  // Allow fetch/XHR to self
        $csp .= "font-src 'self';";                     // Allow fonts from self
        $csp .= "frame-ancestors 'self';";              // Prevent embedding in other sites
        header("Content-Security-Policy: $csp");
    }

    // Cache control for sensitive pages
    if ($isAdmin) {
        header('Cache-Control: no-store, no-cache, must-revalidate, max-age=0');
        header('Pragma: no-cache');
        header('Expires: 0');
    }
}

/**
 * Sanitize output for HTML context.
 *
 * @param string $value The value to escape
 * @return string The escaped value
 */
function paq_escape_html(string $value): string
{
    return htmlspecialchars($value, ENT_QUOTES | ENT_SUBSTITUTE | ENT_HTML5, 'UTF-8');
}

/**
 * Sanitize output for JavaScript context (inside single quotes).
 *
 * @param string $value The value to escape
 * @return string The escaped value safe for JS
 */
function paq_escape_js(string $value): string
{
    // Remove control characters
    $value = preg_replace('/[\x00-\x1F\x7F]/u', '', $value);
    // Escape backslashes and quotes
    return addcslashes($value, '\\' . "'");
}

/**
 * Sanitize output for JSON context.
 *
 * @param string $value The value to escape
 * @return string The escaped value safe for JSON
 */
function paq_escape_json(string $value): string
{
    // json_encode handles most escaping, but we need to ensure UTF-8
    $json = json_encode($value, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    return $json ?: '""';
}

/**
 * Validate and sanitize a string input.
 *
 * @param string $value The input value
 * @param int $maxLength Maximum allowed length (1-65535)
 * @param string|null $pattern Optional regex pattern to validate against
 * @return string The sanitized value
 * @throws InvalidArgumentException If validation fails
 */
function paq_sanitize_string(string $value, int $maxLength = 255, ?string $pattern = null): string
{
    // Check length
    if ($maxLength < 1 || $maxLength > 65535) {
        throw new InvalidArgumentException("maxLength must be between 1 and 65535");
    }
    
    if (mb_strlen($value, 'UTF-8') > $maxLength) {
        throw new InvalidArgumentException("Value exceeds maximum length of $maxLength characters");
    }

    // Validate against pattern if provided
    if ($pattern !== null && !preg_match($pattern, $value)) {
        throw new InvalidArgumentException("Value does not match required pattern");
    }

    // Normalize line endings and trim
    $value = str_replace(["\r\n", "\r"], "\n", $value);
    $value = trim($value);

    return $value;
}

/**
 * Validate and sanitize an integer input.
 *
 * @param int|string|float $value The input value
 * @param int|null $min Minimum allowed value (null for no minimum)
 * @param int|null $max Maximum allowed value (null for no maximum)
 * @return int The validated integer
 * @throws InvalidArgumentException If validation fails
 */
function paq_sanitize_int($value, ?int $min = null, ?int $max = null): int
{
    // Convert to integer
    if (is_string($value) && !ctype_digit($value)) {
        throw new InvalidArgumentException("Value must be an integer");
    }
    
    if (is_float($value)) {
        throw new InvalidArgumentException("Value must be an integer, not a float");
    }

    $intValue = (int)$value;

    // Check minimum
    if ($min !== null && $intValue < $min) {
        throw new InvalidArgumentException("Value must be at least $min");
    }

    // Check maximum
    if ($max !== null && $intValue > $max) {
        throw new InvalidArgumentException("Value must be at most $max");
    }

    return $intValue;
}

/**
 * Validate and sanitize a float input.
 *
 * @param int|string|float $value The input value
 * @param float|null $min Minimum allowed value (null for no minimum)
 * @param float|null $max Maximum allowed value (null for no maximum)
 * @return float The validated float
 * @throws InvalidArgumentException If validation fails
 */
function paq_sanitize_float($value, ?float $min = null, ?float $max = null): float
{
    // Convert to float
    if (is_string($value) && !is_numeric($value)) {
        throw new InvalidArgumentException("Value must be a number");
    }
    
    if (is_array($value) || is_object($value) || is_bool($value)) {
        throw new InvalidArgumentException("Value must be a number");
    }

    $floatValue = (float)$value;

    // Check for NaN and infinity
    if (is_nan($floatValue)) {
        throw new InvalidArgumentException("Value must be a valid number");
    }
    
    if (is_infinite($floatValue)) {
        throw new InvalidArgumentException("Value must be finite");
    }

    // Check minimum
    if ($min !== null && $floatValue < $min) {
        throw new InvalidArgumentException("Value must be at least $min");
    }

    // Check maximum
    if ($max !== null && $floatValue > $max) {
        throw new InvalidArgumentException("Value must be at most $max");
    }

    return $floatValue;
}

/**
 * Validate a path is within an allowed directory.
 *
 * @param string $path The path to validate (relative path)
 * @param string $baseDir The base directory that the path must be within (absolute path)
 * @return string The validated absolute path
 * @throws InvalidArgumentException If the path escapes the base directory or is invalid
 */
function paq_validate_path(string $path, string $baseDir): string
{
    // Check for directory traversal attempts
    if (strpos($path, '..') !== false) {
        throw new InvalidArgumentException("Path contains directory traversal attempt");
    }

    // Normalize paths
    $baseDir = rtrim($baseDir, '/\\') . DIRECTORY_SEPARATOR;
    $fullPath = realpath($baseDir . ltrim($path, '/\\'));

    if ($fullPath === false) {
        throw new InvalidArgumentException("Invalid path: $path");
    }

    // Check if path is within base directory
    $baseReal = realpath($baseDir);
    if ($baseReal === false || strpos($fullPath, $baseReal) !== 0) {
        throw new InvalidArgumentException("Path escapes the base directory");
    }

    return $fullPath;
}

/**
 * Generate a secure random token.
 *
 * @param int $length Token length in bytes
 * @return string The random token (hex encoded)
 */
function paq_random_token(int $length = 32): string
{
    return bin2hex(random_bytes($length));
}

/**
 * Get a validated string from $_GET or return default.
 *
 * @param string $key The parameter key (will be cast to string)
 * @param int|null $maxLength Maximum length (1-65535, null for no limit)
 * @param string|null $default Default value if not set or invalid
 * @return string|null The validated string
 */
function paq_get_string(string $key, ?int $maxLength = 255, ?string $default = null): ?string
{
    if (!isset($_GET[$key])) {
        return $default;
    }
    
    $value = $_GET[$key];
    if (!is_string($value) && !is_numeric($value) && !is_int($value) && !is_float($value)) {
        return $default;
    }
    
    try {
        return paq_sanitize_string((string)$value, $maxLength ?? 65535);
    } catch (InvalidArgumentException) {
        return $default;
    }
}

/**
 * Get a validated integer from $_GET or return default.
 *
 * @param string $key The parameter key
 * @param int|null $min Minimum value (null for no minimum)
 * @param int|null $max Maximum value (null for no maximum)
 * @param int|null $default Default value if not set
 * @return int|null The validated integer
 */
function paq_get_int(string $key, ?int $min = null, ?int $max = null, ?int $default = null): ?int
{
    if (!isset($_GET[$key])) {
        return $default;
    }
    
    try {
        return paq_sanitize_int($_GET[$key], $min, $max);
    } catch (InvalidArgumentException) {
        return $default;
    }
}

/**
 * Get a validated boolean from $_GET or return default.
 *
 * @param string $key The parameter key
 * @param bool $default Default value if not set
 * @return bool The validated boolean
 */
function paq_get_bool(string $key, bool $default = false): bool
{
    if (!isset($_GET[$key])) {
        return $default;
    }
    
    $value = $_GET[$key];
    if (is_bool($value)) {
        return $value;
    }
    if (is_string($value)) {
        return in_array(strtolower($value), ['1', 'true', 'yes', 'on'], true);
    }
    if (is_numeric($value)) {
        return (int)$value !== 0;
    }
    
    return $default;
}

/**
 * Get a validated string from $_POST or return default.
 *
 * @param string $key The parameter key
 * @param int|null $maxLength Maximum length (null for no limit)
 * @param string|null $default Default value if not set
 * @return string|null The validated string
 */
function paq_post_string(string $key, ?int $maxLength = 255, ?string $default = null): ?string
{
    if (!isset($_POST[$key])) {
        return $default;
    }
    
    $value = $_POST[$key];
    if (!is_string($value) && !is_numeric($value)) {
        return $default;
    }
    
    return paq_sanitize_string((string)$value, $maxLength);
}

/**
 * Get a validated integer from $_POST or return default.
 *
 * @param string $key The parameter key
 * @param int|null $min Minimum value (null for no minimum)
 * @param int|null $max Maximum value (null for no maximum)
 * @param int|null $default Default value if not set
 * @return int|null The validated integer
 */
function paq_post_int(string $key, ?int $min = null, ?int $max = null, ?int $default = null): ?int
{
    if (!isset($_POST[$key])) {
        return $default;
    }
    
    try {
        return paq_sanitize_int($_POST[$key], $min, $max);
    } catch (InvalidArgumentException) {
        return $default;
    }
}

/**
 * Get a validated boolean from $_POST or return default.
 *
 * @param string $key The parameter key
 * @param bool $default Default value if not set
 * @return bool The validated boolean
 */
function paq_post_bool(string $key, bool $default = false): bool
{
    if (!isset($_POST[$key])) {
        return $default;
    }
    
    $value = $_POST[$key];
    if (is_bool($value)) {
        return $value;
    }
    if (is_string($value)) {
        return in_array(strtolower($value), ['1', 'true', 'yes', 'on'], true);
    }
    if (is_numeric($value)) {
        return (int)$value !== 0;
    }
    
    return $default;
}

/**
 * Get and validate JSON input from php://input.
 *
 * @param int $maxDepth Maximum JSON depth (to prevent DoS via deeply nested JSON)
 * @param int $maxSize Maximum input size in bytes
 * @return array The decoded JSON array
 * @throws InvalidArgumentException If JSON is invalid or too large
 */
function paq_get_json_input(int $maxDepth = 10, int $maxSize = 65536): array
{
    // Check content length
    $contentLength = (int)($_SERVER['CONTENT_LENGTH'] ?? 0);
    if ($contentLength > $maxSize) {
        throw new InvalidArgumentException("Request body too large");
    }
    
    // Read input
    $raw = file_get_contents('php://input');
    if ($raw === false) {
        throw new InvalidArgumentException("Failed to read request body");
    }
    
    // Check size
    if (strlen($raw) > $maxSize) {
        throw new InvalidArgumentException("Request body too large");
    }
    
    // Decode JSON
    $data = json_decode($raw, true, $maxDepth);
    if (!is_array($data)) {
        throw new InvalidArgumentException("Invalid JSON");
    }
    
    return $data;
}
