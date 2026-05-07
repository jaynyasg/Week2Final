# OpenEMR dashboard-readiness probe — 2026-05-06

- base: `https://clinical-copilot-4kwb.onrender.com`
- test patient: `f1aa52b9-aded-3188-9386-012244805ebf`
- SPA origin assumed: `http://localhost:5173`

## 1. OIDC discovery

- `GET /oauth2/default/.well-known/openid-configuration` -> **200**
**/oauth2/default/.well-known/openid-configuration**

```
{
  "issuer": "https://clinical-copilot-4kwb.onrender.com/oauth2/default",
  "authorization_endpoint": "https://clinical-copilot-4kwb.onrender.com/oauth2/default/authorize",
  "token_endpoint": "https://clinical-copilot-4kwb.onrender.com/oauth2/default/token",
  "jwks_uri": "https://clinical-copilot-4kwb.onrender.com/oauth2/default/jwk",
  "userinfo_endpoint": "https://clinical-copilot-4kwb.onrender.com/oauth2/default/userinfo",
  "registration_endpoint": "https://clinical-copilot-4kwb.onrender.com/oauth2/default/registration",
  "end_session_endpoint": "https://clinical-copilot-4kwb.onrender.com/oauth2/default/logout",
  "introspection_endpoint": "https://clinical-copilot-4kwb.onrender.com/oauth2/default/introspect",
  "scopes_supported": [
    "openid",
    "fhirUser",
    "online_access",
    "offline_access",
    "launch",
    "launch/patient",
    "api:oemr",
    "api:fhir",
    "api:port",
    "system/Patient.$export",
    "system/Group.$export",
    "system/*.$bulkdata-status",
    "system/*.$export",
    "profile",
    "name",
    "address",
    "given_name",
    "family_name",
    "nickname",
    "phone",
    "phone_verified",
    "email",
    "email_verified",
    "site:default",
    "patient/AllergyIntolerance.read",
    "patient/Appointment.read",
    "patient/Binary.read",
    "patient/CarePlan.read",
    "patient/CareTeam.read",
    "patient/Condition.read",
    "patient/Coverage.read",
    "patient/Device.read",
    "patient/DiagnosticReport.read",
    "patient/DocumentReference.$docref",
    "patient/DocumentReference.read",
    "patient/Encounter.read",
    "patient/Goal.read",
    "patient/Immunization.read",
    "patient/Location.read",
    "patient/Medication.read",
    "patient/MedicationRequest.read",
    "patient/Observation.read",
    "patient/Organization.read",
    "patient/Patient.read",
    "patient/Person.read",
    "patient/Practitioner.read",
    "patient/Procedure.read",
    "patient/Provenance.read",
    "system/AllergyIntolerance.read",
    "system/Appointment.read",
    "system/Binary.read",
    "system/CarePlan.read",
    "system/CareTeam.read",
    "system/Condition.read",
    "system/Coverage.read",
    "system/Device.read",
    "system/DiagnosticReport.read",
    "system/DocumentReference.$docref",
    "system/DocumentReference.read",
    "system/Encounter.read",
    "system/Goal.read",
    "system/Group.read",
    "system/Immunization.read",
    "system/Location.read",
    "system/Medication.read",
    "system/MedicationRequest.read",
    "system/Observation.read",
    "system/Organization.read",
    "system/Patient.read",
    "system/Person.read",
    "system/Practitioner.read",
    "system/PractitionerRole.read",
    "system/Procedure.read",
    "system/Provenance.read",
    "system/ValueSet.read",
    "user/AllergyIntolerance.read",
    "user/Appointment.read",
    "user/Binary.read",
    "user/CarePlan.read",
    "user/CareTeam.read",
    "user/Condition.read",
    "user/Coverage.read",
    "user/Device.read",
    "user/DiagnosticReport.read",
    "user/DocumentReference.$docref",
    "user/DocumentReference.read",
    "user/Encounter.read",
    "user/Goal.read",
    "user/Immunization.read",
    "user/Location.read",
    "user/Medication.read",
    "user/MedicationRequest.read",
    "user/Observation.read",
    "user/Organization.read",
    "user/Organization.write",
    "user/Patient.read",
    "user/Patient.write",
    "user/Person.read",
    "user/Practitioner.read",
    "user/Practitioner.write",
    "user/PractitionerRole.read",
    "user/Procedure.read",
    "user/Provenance.read",
    "user/ValueSet.read",
    "openid",
    "profile",
    "name",
    "address",
    "given_name",
    "family_name",
    "nickname",
    "phone",
    "phone_verified",
    "email",
    "email_verified",
    "offline_access",
    "api:oemr",
    "api:fhir",
    "api:port",
    "site:default",
    "patient/appointment.read",
    "patient/encounter.read",
    "patient/patient.read",
    "system/allergy.read",
    "system/allergy.write",
    "system/appointment.read",
    "system/appointment.write",
    "system/dental_issue.read",
    "system/dental_issue.write",
    "system/document.read",
    "system/document.write",
    "system/drug.read",
    "system/encounter.read",
    "system/encounter.write",
    "system/facility.read",
    "system/facility.write",
    "system/immunization.read",
    "system/insurance.read",
    "system/insurance.write",
    "system/insurance_company.read",
    "system/insurance_company.write",
    "system/insurance_type.read",
    "system/list.read",
    "system/medical_problem.read",
    "system/medical_problem.write",
    "system/medication.read",
    "system/medication.write",
    "system/message.write",
    "system/patient.read",
    "system/patient.write",
    "system/practitioner.read",
    "system/practitioner.write",
    "system/prescription.read",
    "system/procedure.read",
    "system/soap_note.read",
    "system/soap_note.write",
    "system/surgery.read",
    "system/surgery.write",
    "system/vital.read",
    "system/vital.write",
    "user/allergy.read",
    "user/allergy.write",
    "user/appointment.read",
    "user/appointment.write",
    "user/dental_issue.read",
    "user/dental_issue.write",
    "user/document.read",
    "user/document.write",
    "user/drug.read",
    "user/encounter.read",
    "user/encounter.write",
    "user/facility.read",
    "user/facility.write",
    "user/immunization.read",
    "user/insurance.read",
    "user/insurance.write",
    "user/insurance_company.read",
    "user/insurance_company.write",
    "user/insurance_type.read",
    "user/list.read",
    "user/medical_problem.read",
    "user/medical_problem.write",
    "user/medication.read",
    "user/medication.write",
    "user/message.write",
    "user/patient.read",
    "user/patient.write",
    "user/practitioner.read",
    "user/practitioner.write",
    "user/prescription.read",
    "user/procedure.read",
    "user/soap_note.read",
    "user/soap_note.write",
    "user/surgery.read",
    "user/surgery.write",
    "user/transaction.read",
    "user/transaction.write",
    "user/user.read",
    "user/vital.read",
    "user/vital.write"
  ],
  "response_types_supported": [
    "code",
    "token",
    "id_token",
    "code token",
    "code id_token",
    "token id_token",
    "code token id_token"
  ],
  "code_challenge_methods_supported": [
    "S256",
    "plain"
  ],
  "grant_types_supported": [
    "authorization_code",
    "password",
    "refresh_token"
  ],
  "response_modes_supported": [
    "query",
    "fragment",
    "form_post"
  ],
  "subject_types_supported": [
    "public"
  ],
  "claims_supported": [
    "profile",
    "email",
    "email_verified",
    "phone",
    "phone_verified",
    "family_name",
    "given_name",
    "fhirUser",
    "locale",
    "api:oemr",
    "api:fhir",
    "api:port",
    "aud",
    "iat",
    "iss",
    "exp",
    "sub"
  ],
  "require_request_uri_registration": [
    "false"
  ],
  "id_token_signing_alg_values_supported": [
    "RS256"
  ],
  "token_endpoint_auth_methods_supported": [
    "client_secret_post"
  ],
  "token_endpoint_auth_signing_alg_values_supported": [
    "RS256",
    "RS384"
  ],
  "claims_locales_supported": [
    "en-US"
  ],
  "ui_locales_supported": [
    "en-US"
  ]
}
```

- `GET /oauth2/default/.well-known/smart-configuration` -> **200**
- `GET /.well-known/openid-configuration` -> **404**

**scopes_supported (200 entries):**

  - `openid`
  - `fhirUser`
  - `online_access`
  - `offline_access`
  - `launch`
  - `launch/patient`
  - `api:oemr`
  - `api:fhir`
  - `api:port`
  - `system/Patient.$export`
  - `system/Group.$export`
  - `system/*.$bulkdata-status`
  - `system/*.$export`
  - `profile`
  - `name`
  - `address`
  - `given_name`
  - `family_name`
  - `nickname`
  - `phone`
  - `phone_verified`
  - `email`
  - `email_verified`
  - `site:default`
  - `patient/AllergyIntolerance.read`
  - `patient/Appointment.read`
  - `patient/Binary.read`
  - `patient/CarePlan.read`
  - `patient/CareTeam.read`
  - `patient/Condition.read`
  - `patient/Coverage.read`
  - `patient/Device.read`
  - `patient/DiagnosticReport.read`
  - `patient/DocumentReference.$docref`
  - `patient/DocumentReference.read`
  - `patient/Encounter.read`
  - `patient/Goal.read`
  - `patient/Immunization.read`
  - `patient/Location.read`
  - `patient/Medication.read`
  - `patient/MedicationRequest.read`
  - `patient/Observation.read`
  - `patient/Organization.read`
  - `patient/Patient.read`
  - `patient/Person.read`
  - `patient/Practitioner.read`
  - `patient/Procedure.read`
  - `patient/Provenance.read`
  - `system/AllergyIntolerance.read`
  - `system/Appointment.read`
  - `system/Binary.read`
  - `system/CarePlan.read`
  - `system/CareTeam.read`
  - `system/Condition.read`
  - `system/Coverage.read`
  - `system/Device.read`
  - `system/DiagnosticReport.read`
  - `system/DocumentReference.$docref`
  - `system/DocumentReference.read`
  - `system/Encounter.read`
  - `system/Goal.read`
  - `system/Group.read`
  - `system/Immunization.read`
  - `system/Location.read`
  - `system/Medication.read`
  - `system/MedicationRequest.read`
  - `system/Observation.read`
  - `system/Organization.read`
  - `system/Patient.read`
  - `system/Person.read`
  - `system/Practitioner.read`
  - `system/PractitionerRole.read`
  - `system/Procedure.read`
  - `system/Provenance.read`
  - `system/ValueSet.read`
  - `user/AllergyIntolerance.read`
  - `user/Appointment.read`
  - `user/Binary.read`
  - `user/CarePlan.read`
  - `user/CareTeam.read`
  - `user/Condition.read`
  - `user/Coverage.read`
  - `user/Device.read`
  - `user/DiagnosticReport.read`
  - `user/DocumentReference.$docref`
  - `user/DocumentReference.read`
  - `user/Encounter.read`
  - `user/Goal.read`
  - `user/Immunization.read`
  - `user/Location.read`
  - `user/Medication.read`
  - `user/MedicationRequest.read`
  - `user/Observation.read`
  - `user/Organization.read`
  - `user/Organization.write`
  - `user/Patient.read`
  - `user/Patient.write`
  - `user/Person.read`
  - `user/Practitioner.read`
  - `user/Practitioner.write`
  - `user/PractitionerRole.read`
  - `user/Procedure.read`
  - `user/Provenance.read`
  - `user/ValueSet.read`
  - `openid`
  - `profile`
  - `name`
  - `address`
  - `given_name`
  - `family_name`
  - `nickname`
  - `phone`
  - `phone_verified`
  - `email`
  - `email_verified`
  - `offline_access`
  - `api:oemr`
  - `api:fhir`
  - `api:port`
  - `site:default`
  - `patient/appointment.read`
  - `patient/encounter.read`
  - `patient/patient.read`
  - `system/allergy.read`
  - `system/allergy.write`
  - `system/appointment.read`
  - `system/appointment.write`
  - `system/dental_issue.read`
  - `system/dental_issue.write`
  - `system/document.read`
  - `system/document.write`
  - `system/drug.read`
  - `system/encounter.read`
  - `system/encounter.write`
  - `system/facility.read`
  - `system/facility.write`
  - `system/immunization.read`
  - `system/insurance.read`
  - `system/insurance.write`
  - `system/insurance_company.read`
  - `system/insurance_company.write`
  - `system/insurance_type.read`
  - `system/list.read`
  - `system/medical_problem.read`
  - `system/medical_problem.write`
  - `system/medication.read`
  - `system/medication.write`
  - `system/message.write`
  - `system/patient.read`
  - `system/patient.write`
  - `system/practitioner.read`
  - `system/practitioner.write`
  - `system/prescription.read`
  - `system/procedure.read`
  - `system/soap_note.read`
  - `system/soap_note.write`
  - `system/surgery.read`
  - `system/surgery.write`
  - `system/vital.read`
  - `system/vital.write`
  - `user/allergy.read`
  - `user/allergy.write`
  - `user/appointment.read`
  - `user/appointment.write`
  - `user/dental_issue.read`
  - `user/dental_issue.write`
  - `user/document.read`
  - `user/document.write`
  - `user/drug.read`
  - `user/encounter.read`
  - `user/encounter.write`
  - `user/facility.read`
  - `user/facility.write`
  - `user/immunization.read`
  - `user/insurance.read`
  - `user/insurance.write`
  - `user/insurance_company.read`
  - `user/insurance_company.write`
  - `user/insurance_type.read`
  - `user/list.read`
  - `user/medical_problem.read`
  - `user/medical_problem.write`
  - `user/medication.read`
  - `user/medication.write`
  - `user/message.write`
  - `user/patient.read`
  - `user/patient.write`
  - `user/practitioner.read`
  - `user/practitioner.write`
  - `user/prescription.read`
  - `user/procedure.read`
  - `user/soap_note.read`
  - `user/soap_note.write`
  - `user/surgery.read`
  - `user/surgery.write`
  - `user/transaction.read`
  - `user/transaction.write`
  - `user/user.read`
  - `user/vital.read`
  - `user/vital.write`


## 2. OAuth endpoint reachability + PKCE registration

- `GET authorization_endpoint` (https://clinical-copilot-4kwb.onrender.com/oauth2/default/authorize) -> **400**: {"error":"unsupported_grant_type","error_description":"The authorization grant type is not supported by the authorizatio...
- `GET token_endpoint` (https://clinical-copilot-4kwb.onrender.com/oauth2/default/token) -> **400**: {"error":"invalid_request","error_description":"Bad request","message":"Bad request"}
- `GET registration_endpoint` (https://clinical-copilot-4kwb.onrender.com/oauth2/default/registration) -> **400**: {"error":"invalid_client_metadata","error_description":"Unexpected content type","message":"Unexpected content type"}

**Public-client (PKCE) dynamic registration probe — scope variants**

**V1 api:fhir aggregate -> POST registration (400)**

```
scope_requested = openid offline_access fhirUser launch/patient api:fhir

{"error":"invalid_client_metadata","error_description":"Unsupported token_endpoint_auth_method value : none","message":"Unsupported token_endpoint_auth_method value : none"}
```

**V2 enumerated patient/<Resource>.read -> POST registration (400)**

```
scope_requested = openid offline_access fhirUser launch/patient patient/Patient.read patient/Appointment.read patient/Condition.read patient/AllergyIntolerance.read patient/MedicationRequest.read patient/CareTeam.read

{"error":"invalid_client_metadata","error_description":"Unsupported token_endpoint_auth_method value : none","message":"Unsupported token_endpoint_auth_method value : none"}
```

**V3 minimal (no resource scopes) -> POST registration (400)**

```
scope_requested = openid offline_access fhirUser launch/patient

{"error":"invalid_client_metadata","error_description":"Unsupported token_endpoint_auth_method value : none","message":"Unsupported token_endpoint_auth_method value : none"}
```


## 3. CORS preflight from SPA origin

- `OPTIONS /apis/default/fhir/Patient/f1aa52b9-aded-3188-9386-012244805ebf` (Origin=http://localhost:5173) -> **200** ACAO=http://localhost:5173 ACAM=GET, HEAD, POST, PUT, DELETE, TRACE, OPTIONS
- `OPTIONS /apis/default/fhir/Appointment?patient=f1aa52b9-aded-3188-9386-012244805ebf` (Origin=http://localhost:5173) -> **200** ACAO=http://localhost:5173 ACAM=GET, HEAD, POST, PUT, DELETE, TRACE, OPTIONS
- `OPTIONS /oauth2/default/token` (Origin=http://localhost:5173) -> **200** ACAO=* ACAM=GET, HEAD, POST, PUT, DELETE, TRACE, OPTIONS

## 4. FHIR read shapes for dashboard cards

- **Patient header** `/apis/default/fhir/Patient/f1aa52b9-aded-3188-9386-012244805ebf` -> **401** 
- **Appointment (R8)** `/apis/default/fhir/Appointment?patient=f1aa52b9-aded-3188-9386-012244805ebf` -> **401** 
- **AllergyIntolerance (R7)** `/apis/default/fhir/AllergyIntolerance?patient=f1aa52b9-aded-3188-9386-012244805ebf` -> **401** 
- **Condition / Problem List (R7)** `/apis/default/fhir/Condition?patient=f1aa52b9-aded-3188-9386-012244805ebf` -> **401** 
- **MedicationRequest (R7)** `/apis/default/fhir/MedicationRequest?patient=f1aa52b9-aded-3188-9386-012244805ebf` -> **401** 
- **MedicationStatement (R7 alt)** `/apis/default/fhir/MedicationStatement?patient=f1aa52b9-aded-3188-9386-012244805ebf` -> **404** 
- **CareTeam (R7)** `/apis/default/fhir/CareTeam?patient=f1aa52b9-aded-3188-9386-012244805ebf` -> **401** 

## Verdict checklist

- [ ] OIDC discovery doc returned 200 with `authorization_endpoint`, `token_endpoint`, `registration_endpoint`.
- [ ] Public-client PKCE registration accepted (`token_endpoint_auth_method: none`).
- [ ] CORS preflight returns ACAO matching SPA origin (or `*`) on FHIR + token endpoints.
- [ ] FHIR reads return Bundles for Appointment, CareTeam, Condition, MedicationRequest, AllergyIntolerance with non-empty `entry[]` for Maurice/Synthea seed.

If any of the first three boxes is unchecked, the SPA needs a thin BFF (FastAPI) that signs requests with the existing client_credentials writer credentials. Document that pivot in `migration.md`.
