<?php
/**
 * Co-Pilot appointment proxy. Server-side one-click appointment creation
 * for the F1 SPA flow. See migration.md "Calendar handoff".
 */

require_once __DIR__ . "/globals.php";

use OpenEMR\Common\Csrf\CsrfUtils;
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

// 4. UUID → pid + display name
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

// 5. Compute end time
$startTimeFull = $startime . ':00';
$startSecs = (int)substr($startime, 0, 2) * 3600 + (int)substr($startime, 3, 2) * 60;
$endSecs   = $startSecs + $duration;
$endTime   = sprintf('%02d:%02d:00', intdiv($endSecs, 3600), intdiv($endSecs % 3600, 60));
$providerId = (int)($_SESSION['authUserID'] ?? 1);

// 6. INSERT
//    pc_catid=5 (Office Visit) — universal default.
//    pc_apptstatus='P' (Pending) — explicit appointment status.
//    pc_eventstatus=1 (active) — without this the calendar may treat the row
//      as soft-deleted/hidden depending on build.
//    pc_sharing=1 — visible to other clinicians who have access to the patient.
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

// Read inserted row back, including all columns we care about for diagnosis
$verifyRow = sqlQuery(
    "SELECT * FROM openemr_postcalendar_events WHERE pc_eid = ? LIMIT 1",
    [$eid]
);

// Diagnostic: fetch any OTHER appointment in the table (e.g. Synthea-seeded
// or manually-created) for side-by-side schema comparison
$compareRow = sqlQuery(
    "SELECT * FROM openemr_postcalendar_events
     WHERE pc_eid != ? ORDER BY pc_eid DESC LIMIT 1",
    [$eid]
);

// 7. Three candidate calendar URLs
$siteId = $_SESSION['site_id'];
try { $tabToken = CsrfUtils::collectCsrfToken(); } catch (\Throwable $e) { $tabToken = ''; }
$privKey = $_SESSION['csrf_private_key'] ?? '';
$calendarDirectUrl = '/interface/main/calendar/index.php?site=' . urlencode($siteId)
    . '&pc_dateview=' . urlencode($date);
$tabsUrl = '/interface/main/tabs/main.php?token_main=' . urlencode($tabToken) . '&site=' . urlencode($siteId);

http_response_code(200);
header('Content-Type: text/html; charset=utf-8');
?>
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Appointment Created — Clinical Co-Pilot</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 720px; margin: 32px auto;
           padding: 0 16px; color: #222; line-height: 1.5; }
    h1 { color: #1a73e8; margin-top: 0; }
    .ok { color: #1e7e34; font-size: 1.2em; }
    .card { border: 1px solid #d9dee5; border-radius: 8px; padding: 16px;
            background: #f7f9fc; margin: 16px 0; }
    .card dl { margin: 0; display: grid; grid-template-columns: max-content 1fr; gap: 4px 12px; }
    .card dt { color: #555; }
    .card dd { margin: 0; font-weight: 500; }
    .card pre { font-size: 0.78em; overflow-x: auto; margin: 8px 0; padding: 8px;
                background: #fff; border: 1px solid #e0e3e8; border-radius: 4px; }
    .links { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 24px; }
    .links a { padding: 8px 14px; background: #1a73e8; color: #fff; text-decoration: none;
               border-radius: 4px; font-size: 0.95em; }
    .links a.secondary { background: #fff; color: #1a73e8; border: 1px solid #1a73e8; }
    .note { font-size: 0.85em; color: #666; margin-top: 16px; }
    .diff { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
    .diff > div { font-size: 0.78em; }
    .diff h4 { margin: 0 0 6px; font-size: 0.85em; color: #555; }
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
      <dt>Start time (UTC)</dt><dd><?= htmlspecialchars($startime) ?></dd>
      <dt>Event id</dt><dd><?= htmlspecialchars((string)$eid) ?></dd>
    </dl>
  </div>

  <details class="card">
    <summary style="cursor: pointer; color: #555;">DB row comparison (debug)</summary>
    <div class="diff">
      <div>
        <h4>Our row (eid <?= $eid ?>)</h4>
        <pre><?= htmlspecialchars(print_r($verifyRow, true)) ?></pre>
      </div>
      <div>
        <h4>Compare row (most recent existing)</h4>
        <pre><?= htmlspecialchars(print_r($compareRow, true)) ?></pre>
      </div>
    </div>
    <p class="note">Field-by-field comparison reveals which columns differ
    between our INSERT and OpenEMR's own form-saved appointments. Any column
    with different values may be why the calendar UI filters out our row.</p>
  </details>

  <div class="links">
    <a href="<?= htmlspecialchars($calendarDirectUrl) ?>">Open Calendar (direct) →</a>
    <a class="secondary" href="<?= htmlspecialchars($tabsUrl) ?>">Try Tabs UI →</a>
    <a class="secondary" href="javascript:window.close();">Close this tab</a>
  </div>
</body>
</html>
