<?php
/**
 * Co-Pilot appointment proxy.
 *
 * Server-side one-click appointment creation for the F1 SPA on-call
 * scheduling flow. Bypasses OpenEMR's add_edit_event.php form (which has
 * cross-origin CSRF + per-build URL pre-fill quirks) by inserting directly
 * into openemr_postcalendar_events using the legacy PHP session for auth.
 *
 * Usage (GET):
 *
 *   /interface/copilot_appointment_proxy.php
 *     ?site=default
 *     &date=YYYY-MM-DD
 *     &startime=HH:MM                 (local, naïve — matches pc_startTime convention)
 *     &duration=3600                  (seconds; default 3600 = 1 hour)
 *     &fhir_patient_id=<UUID>         (mapped → openemr.patient_data.pid)
 *     &description=<URL-encoded text> (becomes pc_hometext / Comments)
 *     &title=<URL-encoded text>       (becomes pc_title; default "On-Call Video Visit")
 *
 * Auth: requires an active OpenEMR PHP session ($_SESSION['authUser']).
 * Security: GET write, mitigated by (a) session auth, (b) Referer allow-list
 * (lenient on empty Referer), (c) per-row audit log via SystemLogger.
 *
 * On success, renders an HTML confirmation page. Clinician views the booked
 * appointment in their already-open OpenEMR tab (Calendar tab → booked date)
 * — see migration.md "Calendar handoff" for the documented hybrid workflow.
 *
 * Owned by the F1 ambitious-track flow.
 */

require_once __DIR__ . "/globals.php";

use OpenEMR\Common\Logging\SystemLogger;
use OpenEMR\Common\Uuid\UuidRegistry;

// 1. Auth gate
if (empty($_SESSION['authUser']) || empty($_SESSION['site_id'])) {
    header("Location: /interface/login/login.php?site=" . urlencode($_GET['site'] ?? 'default'));
    exit;
}

// 2. Allow-list Referer (lenient — empty Referer accepted on session auth).
$allowedOriginPrefixes = [
    'https://clinical-agent-sl9y.onrender.com/',
    'https://clinical-agent-sl9y.onrender.com/',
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
    exit;
}

// 3. Input validation
$date          = trim($_GET['date'] ?? '');
$startime      = trim($_GET['startime'] ?? '09:00');
$duration      = (int)($_GET['duration'] ?? 3600);
$fhirPatientId = trim($_GET['fhir_patient_id'] ?? '');
$description   = $_GET['description'] ?? '';
$title         = trim($_GET['title'] ?? 'On-Call Video Visit');

if (!preg_match('/^\d{4}-\d{2}-\d{2}$/', $date)) { http_response_code(400); echo "Invalid date"; exit; }
if (!preg_match('/^\d{2}:\d{2}$/', $startime)) { http_response_code(400); echo "Invalid time"; exit; }
if ($duration < 300 || $duration > 86400) { http_response_code(400); echo "Invalid duration"; exit; }
if (!preg_match('/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i', $fhirPatientId)) {
    http_response_code(400); echo "Invalid FHIR uuid"; exit;
}

// 4. UUID → pid + display name (with Synthea digit-strip)
$uuidBytes = UuidRegistry::uuidToBytes($fhirPatientId);
$pidRow = sqlQuery("SELECT pid FROM patient_data WHERE uuid = ? LIMIT 1", [$uuidBytes]);
if (!$pidRow || empty($pidRow['pid'])) {
    http_response_code(404); echo "Patient not found"; exit;
}
$pid = (int)$pidRow['pid'];
$nameRow = sqlQuery("SELECT fname, lname FROM patient_data WHERE pid = ? LIMIT 1", [$pid]);
$patientDisplay = trim(
    preg_replace('/\d+$/', '', trim($nameRow['fname'] ?? '')) . ' ' .
    preg_replace('/\d+$/', '', trim($nameRow['lname'] ?? ''))
);
if ($patientDisplay === '') { $patientDisplay = "Patient #" . $pid; }

// 5. Compute end time (also local-naïve)
$startTimeFull = $startime . ':00';
$startSecs = (int)substr($startime, 0, 2) * 3600 + (int)substr($startime, 3, 2) * 60;
$endSecs   = $startSecs + $duration;
$endTime   = sprintf('%02d:%02d:00', intdiv($endSecs, 3600), intdiv($endSecs % 3600, 60));
$providerId = (int)($_SESSION['authUserID'] ?? 1);

// 6. INSERT.
//    pc_catid=5 (Office Visit), pc_apptstatus='P' (Pending),
//    pc_eventstatus=1 (active — not soft-deleted), pc_sharing=1 (visible).
$insertSql = "
    INSERT INTO openemr_postcalendar_events (
        pc_catid, pc_aid, pc_pid, pc_title,
        pc_eventDate, pc_endDate, pc_duration,
        pc_recurrtype, pc_recurrspec, pc_recurrfreq,
        pc_startTime, pc_endTime, pc_alldayevent,
        pc_hometext, pc_apptstatus,
        pc_facility, pc_billing_location, pc_room,
        pc_eventstatus, pc_sharing
    ) VALUES (5, ?, ?, ?, ?, ?, ?, 0, '', 0, ?, ?, 0, ?, 'P', 1, 1, '', 1, 1)
";
$eid = sqlInsert($insertSql, [
    $providerId, $pid, $title, $date, $date, $duration,
    $startTimeFull, $endTime, $description,
]);
(new SystemLogger())->info('CopilotAppointmentProxy: created appointment',
    ['eid' => $eid, 'pid' => $pid, 'aid' => $providerId, 'date' => $date]);

// Format the local time for display (12-hour)
$startDisplay = date('g:i A', strtotime($startime));

http_response_code(200);
header('Content-Type: text/html; charset=utf-8');
?>
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Appointment Created — Clinical Co-Pilot</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 560px; margin: 32px auto;
           padding: 0 16px; color: #222; line-height: 1.5; }
    h1 { color: #1a73e8; margin-top: 0; }
    .ok { color: #1e7e34; font-size: 1.2em; }
    .card { border: 1px solid #d9dee5; border-radius: 8px; padding: 16px;
            background: #f7f9fc; margin: 16px 0; }
    .card dl { margin: 0; display: grid; grid-template-columns: max-content 1fr; gap: 4px 12px; }
    .card dt { color: #555; }
    .card dd { margin: 0; font-weight: 500; }
    .next-steps { font-size: 0.9em; color: #444; }
    .next-steps strong { color: #222; }
    .links { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 24px; }
    .links a { padding: 8px 14px; background: #1a73e8; color: #fff; text-decoration: none;
               border-radius: 4px; font-size: 0.95em; }
  </style>
</head>
<body>
  <h1>✓ Appointment created</h1>
  <p class="ok">The on-call video visit has been written to OpenEMR.</p>

  <div class="card">
    <dl>
      <dt>Patient</dt><dd><?= htmlspecialchars($patientDisplay) ?></dd>
      <dt>Title</dt><dd><?= htmlspecialchars($title) ?></dd>
      <dt>Date</dt><dd><?= htmlspecialchars($date) ?></dd>
      <dt>Start time</dt><dd><?= htmlspecialchars($startDisplay) ?></dd>
      <dt>Event id</dt><dd><?= htmlspecialchars((string)$eid) ?></dd>
    </dl>
  </div>

  <p class="next-steps">
    <strong>Next:</strong> close this tab. The appointment is now visible
    in the SPA's <em>Upcoming Appointments</em> card and in OpenEMR's
    <em>Calendar</em> tab (in your existing OpenEMR session — switch to that
    tab and navigate to <?= htmlspecialchars($date) ?>).
  </p>

  <div class="links">
    <a href="javascript:window.close();">Close this tab</a>
  </div>
</body>
</html>
