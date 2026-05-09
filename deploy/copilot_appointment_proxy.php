<?php

/**
 * Co-Pilot appointment proxy.
 *
 * Server-side one-click appointment creation for the F1 SPA on-call
 * scheduling flow. Bypasses OpenEMR's add_edit_event.php form (which has
 * cross-origin CSRF + per-build URL pre-fill quirks) by inserting directly
 * into openemr_postcalendar_events using the legacy PHP session for auth.
 *
 * Usage (GET — convenient for SPA new-tab navigation):
 *
 *   /interface/copilot_appointment_proxy.php
 *     ?site=default
 *     &date=YYYY-MM-DD
 *     &startime=HH:MM
 *     &duration=3600                  (seconds; default 3600 = 1 hour)
 *     &fhir_patient_id=<UUID>         (mapped → openemr.patient_data.pid)
 *     &description=<URL-encoded text> (becomes pc_hometext / Comments)
 *     &title=<URL-encoded text>       (becomes pc_title; default "On-Call Video Visit")
 *
 * Auth: requires an active OpenEMR PHP session ($_SESSION['authUser']).
 * If unauthenticated → redirect to login.php?site=<site>.
 *
 * Security: this endpoint creates data on GET, which is normally a CSRF
 * anti-pattern. Mitigations:
 *   (a) requires authenticated PHP session,
 *   (b) Referer must match an allow-listed SPA origin OR be absent
 *       (privacy-mode browsers strip Referer; reject only when explicitly
 *       set to a non-allowed origin),
 *   (c) per-row audit log via SystemLogger.
 * Production hardening would be POST + per-form CSRF token via CsrfUtils.
 *
 * Owned by the F1 ambitious-track flow (migration.md "Calendar handoff").
 */

require_once __DIR__ . "/globals.php";

use OpenEMR\Common\Logging\SystemLogger;
use OpenEMR\Common\Uuid\UuidRegistry;

// ---------------------------------------------------------------------------
// 1. Auth gate
// ---------------------------------------------------------------------------
if (empty($_SESSION['authUser']) || empty($_SESSION['site_id'])) {
    $loginUrl = '/interface/login/login.php?site='
        . urlencode($_GET['site'] ?? 'default');
    header("Location: " . $loginUrl);
    exit;
}

// ---------------------------------------------------------------------------
// 2. Allow-list Referer (CSRF mitigation since this is a GET write).
//    Lenient on empty Referer — privacy-mode browsers strip it, and the
//    authenticated session is the primary gate.
// ---------------------------------------------------------------------------
$allowedOriginPrefixes = [
    'https://clinical-agent-sl9y.onrender.com/',
    'https://clinical-agent-vsn0.onrender.com/', // legacy URL kept for safety
    'http://localhost:8000/',
    'http://localhost:5173/',
];
$referer = $_SERVER['HTTP_REFERER'] ?? '';
$refererPresent = ($referer !== '');
$refererAllowed = false;
foreach ($allowedOriginPrefixes as $prefix) {
    if ($refererPresent && strpos($referer, $prefix) === 0) {
        $refererAllowed = true;
        break;
    }
}
// Reject only when Referer is EXPLICITLY set to a non-allowed origin.
// Empty Referer (privacy stripping) is accepted on session auth alone.
if ($refererPresent && !$refererAllowed) {
    http_response_code(403);
    echo "Forbidden: this endpoint is callable only from the Clinical Co-Pilot SPA.\n";
    echo "Got Referer: " . htmlspecialchars($referer) . "\n";
    (new SystemLogger())->warning(
        'CopilotAppointmentProxy: blocked request with disallowed referer',
        ['referer' => $referer]
    );
    exit;
}
if (!$refererPresent) {
    (new SystemLogger())->info(
        'CopilotAppointmentProxy: empty Referer accepted on session auth alone',
        ['user' => $_SESSION['authUser'] ?? '?']
    );
}

// ---------------------------------------------------------------------------
// 3. Input validation
// ---------------------------------------------------------------------------
$date          = trim($_GET['date'] ?? '');
$startime      = trim($_GET['startime'] ?? '09:00');
$duration      = (int)($_GET['duration'] ?? 3600);
$fhirPatientId = trim($_GET['fhir_patient_id'] ?? '');
$description   = $_GET['description'] ?? '';
$title         = trim($_GET['title'] ?? 'On-Call Video Visit');

if (!preg_match('/^\d{4}-\d{2}-\d{2}$/', $date)) {
    http_response_code(400);
    echo "Invalid date format. Expected YYYY-MM-DD; got: " . htmlspecialchars($date);
    exit;
}
if (!preg_match('/^\d{2}:\d{2}$/', $startime)) {
    http_response_code(400);
    echo "Invalid startime. Expected HH:MM; got: " . htmlspecialchars($startime);
    exit;
}
if ($duration < 300 || $duration > 86400) {
    http_response_code(400);
    echo "Invalid duration. Expected 300..86400 seconds; got: $duration";
    exit;
}
if (!preg_match('/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i', $fhirPatientId)) {
    http_response_code(400);
    echo "Invalid FHIR patient id (expected UUID); got: " . htmlspecialchars($fhirPatientId);
    exit;
}

// ---------------------------------------------------------------------------
// 4. Translate FHIR Patient.id UUID → OpenEMR numeric pid
// ---------------------------------------------------------------------------
$uuidBytes = UuidRegistry::uuidToBytes($fhirPatientId);
$pidRow = sqlQuery(
    "SELECT pid FROM patient_data WHERE uuid = ? LIMIT 1",
    [$uuidBytes]
);
if (!$pidRow || empty($pidRow['pid'])) {
    http_response_code(404);
    echo "Patient not found in OpenEMR. FHIR UUID has no matching numeric pid: "
        . htmlspecialchars($fhirPatientId);
    exit;
}
$pid = (int)$pidRow['pid'];

// ---------------------------------------------------------------------------
// 5. Compute end time
// ---------------------------------------------------------------------------
$startTimeFull = $startime . ':00';
$startSecs = (int)substr($startime, 0, 2) * 3600 + (int)substr($startime, 3, 2) * 60;
$endSecs   = $startSecs + $duration;
$endTime   = sprintf('%02d:%02d:00', intdiv($endSecs, 3600), intdiv($endSecs % 3600, 60));

$providerId = (int)($_SESSION['authUserID'] ?? 1);

// ---------------------------------------------------------------------------
// 6. INSERT appointment into openemr_postcalendar_events
//    Mirrors the schema the legacy add_edit_event.php uses on save.
// ---------------------------------------------------------------------------
$insertSql = "
    INSERT INTO openemr_postcalendar_events (
        pc_catid, pc_aid, pc_pid, pc_title,
        pc_eventDate, pc_endDate, pc_duration,
        pc_recurrtype, pc_recurrspec, pc_recurrfreq,
        pc_startTime, pc_endTime, pc_alldayevent,
        pc_hometext, pc_apptstatus, pc_eventtype,
        pc_facility, pc_billing_location, pc_room
    ) VALUES (
        9, ?, ?, ?,
        ?, ?, ?,
        0, '', 0,
        ?, ?, 0,
        ?, '-', 1,
        1, 1, ''
    )
";
$eid = sqlInsert($insertSql, [
    $providerId,
    $pid,
    $title,
    $date,
    $date,
    $duration,
    $startTimeFull,
    $endTime,
    $description,
]);

(new SystemLogger())->info(
    'CopilotAppointmentProxy: created appointment',
    [
        'eid'      => $eid,
        'pid'      => $pid,
        'aid'      => $providerId,
        'date'     => $date,
        'startime' => $startime,
        'duration' => $duration,
    ]
);

// ---------------------------------------------------------------------------
// 7. Redirect to OpenEMR's main screen so the clinician sees their
//    newly-created appointment in the calendar.
// ---------------------------------------------------------------------------
$mainUrl = '/interface/main/main_screen.php?site='
    . urlencode($_SESSION['site_id']);
header("Location: " . $mainUrl);
exit;
