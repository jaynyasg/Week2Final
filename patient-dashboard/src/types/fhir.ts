// Minimal FHIR R4 type subset for what the dashboard reads. Not exhaustive —
// only fields we actually render. OpenEMR's responses include US Core profile
// extensions we ignore for now.

export interface Coding {
  system?: string;
  code?: string;
  display?: string;
}

export interface CodeableConcept {
  coding?: Coding[];
  text?: string;
}

export interface Identifier {
  use?: string;
  type?: CodeableConcept;
  system?: string;
  value?: string;
}

export interface HumanName {
  use?: string;
  family?: string;
  given?: string[];
  prefix?: string[];
  suffix?: string[];
  text?: string;
}

export interface Reference {
  reference?: string;
  display?: string;
}

export interface Period {
  start?: string;
  end?: string;
}

export interface Bundle<T> {
  resourceType: "Bundle";
  type?: string;
  total?: number;
  entry?: Array<{ fullUrl?: string; resource?: T }>;
  link?: Array<{ relation: string; url: string }>;
}

export interface Patient {
  resourceType: "Patient";
  id: string;
  identifier?: Identifier[];
  active?: boolean;
  name?: HumanName[];
  gender?: "male" | "female" | "other" | "unknown" | string;
  birthDate?: string;
  address?: Array<{
    use?: string;
    line?: string[];
    city?: string;
    state?: string;
    postalCode?: string;
  }>;
}

export interface AllergyIntolerance {
  resourceType: "AllergyIntolerance";
  id: string;
  clinicalStatus?: CodeableConcept;
  verificationStatus?: CodeableConcept;
  code?: CodeableConcept;
  patient?: Reference;
  recordedDate?: string;
  reaction?: Array<{ manifestation?: CodeableConcept[]; severity?: string }>;
}

export interface Condition {
  resourceType: "Condition";
  id: string;
  clinicalStatus?: CodeableConcept;
  verificationStatus?: CodeableConcept;
  code?: CodeableConcept;
  subject?: Reference;
  onsetDateTime?: string;
  recordedDate?: string;
}

export interface MedicationRequest {
  resourceType: "MedicationRequest";
  id: string;
  status?: string;
  intent?: string;
  medicationCodeableConcept?: CodeableConcept;
  medicationReference?: Reference;
  subject?: Reference;
  authoredOn?: string;
  dosageInstruction?: Array<{ text?: string }>;
}

export interface CareTeam {
  resourceType: "CareTeam";
  id: string;
  status?: string;
  name?: string;
  subject?: Reference;
  participant?: Array<{
    role?: CodeableConcept[];
    member?: Reference;
  }>;
}

export interface Appointment {
  resourceType: "Appointment";
  id: string;
  status?: string;
  start?: string;
  end?: string;
  description?: string;
  comment?: string;
  serviceType?: CodeableConcept[];
  participant?: Array<{
    actor?: Reference;
    required?: string;
    status?: string;
  }>;
}
