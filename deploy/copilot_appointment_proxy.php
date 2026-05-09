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
 *
 * On success, renders an HTML confirmation page. Includes a link directly
 * to OpenEMR's tabbed UI with a CsrfUtils-generated token_main so the
 * clinician doesn't get bounced to the login form.
 *
 * Owned by the F1 ambitious-track flow (migration.md "Calendar handoff").
 */

require_once __DIR__ . "/globals.php";

use OpenEMR\Common\Csrf\CsrfUtils;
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
// 2. Allow-list Referer (lenient — empty Referer accepted on session auth).
// ---------------------------------------------------------------------------
$allowedOriginPrefixes = [
    'https://clinical-agent-sl9y.onrender.com/',
    'https://clinical-agent-vsn0.onrender.com/',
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
// 4. Translate FHIR Patient.id UUID → OpenEMR numeric pid + display name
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

$nameRow = sqlQuery(
    "SELECT fname, lname FROM patient_data WHERE pid = ? LIMIT 1",
    [$pid]
);
$patientDisplay = trim(
    preg_replace('/\d+$/', '', trim($nameRow['fname'] ?? '')) . ' ' .
    preg_replace('/\d+$/', '', trim($nameRow['lname'] ?? ''))
);
if ($patientDisplay === '') {
    $patientDisplay = "Patient #" . $pid;
}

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
// ---------------------------------------------------------------------------
$insertSql = "
    INSERT INTO openemr_postcalendar_events (
        pc_catid, pc_aid, pc_pid, pc_title,
        pc_eventDate, pc_endDate, pc_duration,
        pc_recurrtype, pc_recurrspec, pc_recurrfreq,
        pc_startTime, pc_endTime, pc_alldayevent,
        pc_hometext, pc_apptstatus,
        pc_facility, pc_billing_location, pc_room
    ) VALUES (
        9, ?, ?, ?,
        ?, ?, ?,
        0, '', 0,
        ?, ?, 0,
        ?, '-',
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
// 7. Build a "Open OpenEMR Calendar" link that uses the existing PHP session
//    plus a CSRF token for the tabs UI. This avoids the login.php detour
//    that would otherwise force the user to re-enter credentials.
//
//    OpenEMR's main_screen.php / tabs/main.php expects token_main URL param
//    matching the session's CSRF token. CsrfUtils::collectCsrfToken() returns
//    that same value (regenerated per-session at login).
// ---------------------------------------------------------------------------
$siteId = $_SESSION['site_id'];
try {
    $tabToken = CsrfUtils::collectCsrfToken();
} catch (\Throwable $e) {
    $tabToken = '';
}

// Primary link: directly into the tabs UI with the matching token. Falls back
// to login.php if no token (which forces re-login but always works).
if ($tabToken !== '') {
    $openCalendarUrl = '/interface/main/tabs/main.php?token_main='
        . urlencode($tabToken)
        . '&site=' . urlencode($siteId);
} else {
    $openCalendarUrl = '/interface/login/login.php?site=' . urlencode($siteId);
}

$displayDate = htmlspecialchars($date);
$displayTime = htmlspecialchars($startime);
$displayPatient = htmlspecialchars($patientDisplay);
$displayTitle = htmlspecialchars($title);
$displayEid = htmlspecialchars((string)$eid);
$displayCalUrl = htmlspecialchars($openCalendarUrl);

http_response_code(200);
header('Content-Type: text/html; charset=utf-8');
?>
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Appointment Created — Clinical Co-Pilot</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 640px; margin: 32px auto;
           padding: 0 16px; color: #222; line-height: 1.5; }
    h1 { color: #1a73e8; margin-top: 0; }
    .ok { color: #1e7e34; font-size: 1.2em; }
    .card { border: 1px solid #d9dee5; border-radius: 8px; padding: 16px; background: #f7f9fc; margin: 16px 0; }
    .card dl { margin: 0; display: grid; grid-template-columns: max-content 1fr; gap: 4px 12px; }
    .card dt { color: #555; }
    .card dd { margin: 0; font-weight: 500; }
    .links { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 24px; }
    .links a { padding: 8px 14px; background: #1a73e8; color: #fff; text-decoration: none;
               border-radius: 4px; font-size: 0.95em; }
    .links a.secondary { background: #fff; color: #1a73e8; border: 1px solid #1a73e8; }
    .note { font-size: 0.85em; color: #666; margin-top: 16px; }
  </style>
</head>
<body>
  <h1>✓ Appointment created</h1>
  <p class="ok">The on-call video visit has been written to OpenEMR.</p>
  <div class="card">
    <dl>
      <dt>Patient</dt><dd><?= $displayPatient ?></dd>
      <dt>Title</dt><dd><?= $displayTitle ?></dd>
      <dt>Date</dt><dd><?= $displayDate ?></dd>
      <dt>Start time</dt><dd><?= $displayTime ?></dd>
      <dt>Event id</dt><dd><?= $displayEid ?></dd>
    </dl>
  </div>
  <p class="note">
    The appointment is now in OpenEMR's <code>openemr_postcalendar_events</code>
    table (row id <?= $displayEid ?>). The link below carries your existing
    session's <code>token_main</code>, so OpenEMR opens directly into the
    tabbed UI without prompting for re-login.
  </p>
  <div class="links">
    <a href="<?= $displayCalUrl ?>">Open OpenEMR Calendar →</a>
    <a class="secondary" href="javascript:window.close();">Close this tab</a>
  </div>
</body>
</html>
