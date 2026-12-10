const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell,
  HeadingLevel, AlignmentType, BorderStyle, WidthType, ShadingType,
  PageNumber, LevelFormat, PageBreak, TabStopType, TabStopPosition,
  UnderlineType
} = require('docx');
const fs = require('fs');

// ── Color palette ──────────────────────────────────────────────────────
const BLUE_DARK   = "1A3A5C";
const BLUE_MID    = "2E75B6";
const BLUE_LIGHT  = "D6E8F7";
const TEAL        = "0F6E56";
const TEAL_LIGHT  = "E1F5EE";
const PURPLE      = "534AB7";
const PURPLE_LIGHT= "EEEDFE";
const AMBER       = "854F0B";
const AMBER_LIGHT = "FAEEDA";
const RED_DARK    = "A32D2D";
const RED_LIGHT   = "FCEBEB";
const GRAY_DARK   = "444441";
const GRAY_LIGHT  = "F1EFE8";
const WHITE       = "FFFFFF";

// ── Border helpers ─────────────────────────────────────────────────────
const thinBorder = { style: BorderStyle.SINGLE, size: 1, color: "CCCCCC" };
const allBorders = { top: thinBorder, bottom: thinBorder, left: thinBorder, right: thinBorder };
const noBorder   = { style: BorderStyle.NONE, size: 0, color: "FFFFFF" };
const noBorders  = { top: noBorder, bottom: noBorder, left: noBorder, right: noBorder };

// ── Helpers ────────────────────────────────────────────────────────────
function h1(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_1,
    spacing: { before: 360, after: 120 },
    border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: BLUE_MID, space: 4 } },
    children: [new TextRun({ text, font: "Arial", size: 32, bold: true, color: BLUE_DARK })]
  });
}

function h2(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_2,
    spacing: { before: 280, after: 100 },
    children: [new TextRun({ text, font: "Arial", size: 26, bold: true, color: BLUE_MID })]
  });
}

function h3(text) {
  return new Paragraph({
    heading: HeadingLevel.HEADING_3,
    spacing: { before: 200, after: 80 },
    children: [new TextRun({ text, font: "Arial", size: 22, bold: true, color: TEAL })]
  });
}

function para(runs, spacing = {}) {
  const children = Array.isArray(runs) ? runs : [new TextRun({ text: runs, font: "Arial", size: 22 })];
  return new Paragraph({ children, spacing: { before: 60, after: 100, ...spacing } });
}

function txt(text, opts = {}) {
  return new TextRun({ text, font: "Arial", size: 22, ...opts });
}

function bold(text, color) {
  return new TextRun({ text, font: "Arial", size: 22, bold: true, color: color || BLUE_DARK });
}

function mono(text) {
  return new TextRun({ text, font: "Courier New", size: 20, color: TEAL });
}

function bullet(text, level = 0) {
  return new Paragraph({
    numbering: { reference: "bullets", level },
    spacing: { before: 40, after: 40 },
    children: Array.isArray(text) ? text : [new TextRun({ text, font: "Arial", size: 22 })]
  });
}

function pageBreak() {
  return new Paragraph({ children: [new PageBreak()] });
}

function spacer(lines = 1) {
  return new Paragraph({ children: [new TextRun("")], spacing: { before: lines * 80, after: 0 } });
}

// ── Info box (colored background paragraph) ────────────────────────────
function infoBox(label, text, bgColor, textColor) {
  return new Table({
    width: { size: 9026, type: WidthType.DXA },
    columnWidths: [9026],
    rows: [new TableRow({
      children: [new TableCell({
        borders: noBorders,
        shading: { fill: bgColor, type: ShadingType.CLEAR },
        margins: { top: 120, bottom: 120, left: 160, right: 160 },
        width: { size: 9026, type: WidthType.DXA },
        children: [new Paragraph({
          spacing: { before: 0, after: 0 },
          children: [
            new TextRun({ text: label + "  ", font: "Arial", size: 22, bold: true, color: textColor }),
            new TextRun({ text, font: "Arial", size: 22, color: textColor })
          ]
        })]
      })]
    })]
  });
}

// ── Two-column row in a table ──────────────────────────────────────────
function twoCol(left, right, leftW = 3000, totalW = 9026) {
  const rightW = totalW - leftW;
  return new TableRow({
    children: [
      new TableCell({
        borders: allBorders,
        width: { size: leftW, type: WidthType.DXA },
        shading: { fill: BLUE_LIGHT, type: ShadingType.CLEAR },
        margins: { top: 80, bottom: 80, left: 120, right: 120 },
        children: [new Paragraph({ children: [bold(left, BLUE_DARK)] })]
      }),
      new TableCell({
        borders: allBorders,
        width: { size: rightW, type: WidthType.DXA },
        margins: { top: 80, bottom: 80, left: 120, right: 120 },
        children: [new Paragraph({ children: Array.isArray(right) ? right : [txt(right)] })]
      })
    ]
  });
}

function dataTable(rows, colWidths) {
  return new Table({
    width: { size: 9026, type: WidthType.DXA },
    columnWidths: colWidths,
    rows
  });
}

// ── App badge row ──────────────────────────────────────────────────────
function appRow(name, color, light, description) {
  return new TableRow({
    children: [
      new TableCell({
        borders: noBorders,
        width: { size: 1800, type: WidthType.DXA },
        shading: { fill: light, type: ShadingType.CLEAR },
        margins: { top: 80, bottom: 80, left: 120, right: 120 },
        children: [new Paragraph({ children: [bold(name, color)] })]
      }),
      new TableCell({
        borders: noBorders,
        width: { size: 7226, type: WidthType.DXA },
        margins: { top: 80, bottom: 80, left: 120, right: 120 },
        children: [new Paragraph({ children: [txt(description)] })]
      })
    ]
  });
}

// ═══════════════════════════════════════════════════════════════════════
// DOCUMENT CONTENT
// ═══════════════════════════════════════════════════════════════════════

const doc = new Document({
  numbering: {
    config: [
      {
        reference: "bullets",
        levels: [
          { level: 0, format: LevelFormat.BULLET, text: "\u2022", alignment: AlignmentType.LEFT,
            style: { paragraph: { indent: { left: 720, hanging: 360 } } } },
          { level: 1, format: LevelFormat.BULLET, text: "\u25E6", alignment: AlignmentType.LEFT,
            style: { paragraph: { indent: { left: 1080, hanging: 360 } } } },
        ]
      },
      {
        reference: "numbers",
        levels: [
          { level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT,
            style: { paragraph: { indent: { left: 720, hanging: 360 } } } },
        ]
      }
    ]
  },
  styles: {
    default: { document: { run: { font: "Arial", size: 22 } } },
    paragraphStyles: [
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { size: 32, bold: true, font: "Arial", color: BLUE_DARK },
        paragraph: { spacing: { before: 360, after: 120 }, outlineLevel: 0 } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { size: 26, bold: true, font: "Arial", color: BLUE_MID },
        paragraph: { spacing: { before: 280, after: 100 }, outlineLevel: 1 } },
      { id: "Heading3", name: "Heading 3", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { size: 22, bold: true, font: "Arial", color: TEAL },
        paragraph: { spacing: { before: 200, after: 80 }, outlineLevel: 2 } },
    ]
  },
  sections: [{
    properties: {
      page: {
        size: { width: 11906, height: 16838 },
        margin: { top: 1440, right: 1260, bottom: 1440, left: 1260 }
      }
    },
    children: [

      // ══════════════════════════════════════
      // COVER / TITLE
      // ══════════════════════════════════════
      spacer(3),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { before: 0, after: 80 },
        children: [new TextRun({ text: "Faculty Management System", font: "Arial", size: 52, bold: true, color: BLUE_DARK })]
      }),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { before: 0, after: 80 },
        children: [new TextRun({ text: "Full Technical Explanation", font: "Arial", size: 32, color: BLUE_MID })]
      }),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { before: 60, after: 60 },
        border: { top: { style: BorderStyle.SINGLE, size: 4, color: BLUE_MID, space: 4 }, bottom: { style: BorderStyle.SINGLE, size: 4, color: BLUE_MID, space: 4 } },
        children: [new TextRun({ text: "A complete guide to architecture, features, and inner workings", font: "Arial", size: 24, italics: true, color: GRAY_DARK })]
      }),
      spacer(2),
      new Paragraph({
        alignment: AlignmentType.CENTER,
        children: [new TextRun({ text: "Built with Django \u00b7 Django REST Framework \u00b7 Alpine.js \u00b7 Tailwind CSS \u00b7 PostgreSQL", font: "Arial", size: 20, color: GRAY_DARK })]
      }),
      spacer(8),

      pageBreak(),

      // ══════════════════════════════════════
      // 1. WHAT IS THIS SYSTEM?
      // ══════════════════════════════════════
      h1("1. What Is This System?"),

      para("The Faculty Management System is a full-stack web application built specifically for Algerian universities that follow the LMD (Licence-Master-Doctorat) academic structure. It replaces paper-based processes and disconnected spreadsheets with a single, integrated platform that handles five core areas of university administration:"),
      spacer(),

      dataTable([
        twoCol("Student attendance", "Automatic QR-code-based attendance for TD and TP sessions, with real-time scanning, absence tracking, exam eligibility calculation, and justification workflows.", 2800),
        twoCol("Academic structure", "Department, level, specialty, course, section, and group management — the full LMD hierarchy. Automatic student enrollment when courses or students are created.", 2800),
        twoCol("Timetable management", "Import weekly schedules from FET (Free Timetabling Software) XML files. The system explodes each weekly activity into individual session dates across the whole semester.", 2800),
        twoCol("Marks and tasks", "Teachers create graded mark sheets and announcements targeted at a section or group. Students see their marks once published.", 2800),
        twoCol("Employee attendance", "Non-teaching staff tracked via biometric fingerprint device. Automated salary deduction for unjustified absences after a 72-hour justification window.", 2800),
      ], [2800, 6226]),

      spacer(),
      infoBox("Key design principle:", "All business logic is in Python service layers, not in views or templates. Views only handle HTTP; templates only handle display. This makes the system easy to test and extend.", BLUE_LIGHT, BLUE_DARK),
      spacer(),

      // ══════════════════════════════════════
      // 2. ARCHITECTURE
      // ══════════════════════════════════════
      h1("2. System Architecture"),

      h2("2.1  High-level structure"),
      para("The system is a Django monolith — a single application with one database (PostgreSQL), deployed on one server. This is intentional: for a university of this scale, a monolith gives simpler deployment, shared database transactions, and lower operational cost compared to microservices."),
      spacer(),
      para("The project is organized into 7 Django apps, each with a clear responsibility:"),
      spacer(),

      new Table({
        width: { size: 9026, type: WidthType.DXA },
        columnWidths: [1800, 7226],
        rows: [
          appRow("accounts", BLUE_DARK, BLUE_LIGHT, "Users, roles, departments, student profiles, teacher profiles. The foundation every other app depends on."),
          appRow("academics", TEAL, TEAL_LIGHT, "Levels, specialties, courses, sections, groups, enrollments, tasks (marks + announcements), and component scores."),
          appRow("scheduling", PURPLE, PURPLE_LIGHT, "Classrooms, timetable entries, and sessions. Handles room/teacher conflict detection and FET import coordination."),
          appRow("attendance", BLUE_MID, BLUE_LIGHT, "QR tokens, attendance records, teacher punctuality logs, absence justifications, and manual absence records."),
          appRow("analytics", AMBER, AMBER_LIGHT, "Dashboards for each role. Aggregates data from all other apps. Does not own any models of its own."),
          appRow("ingestion", RED_DARK, RED_LIGHT, "FET XML import pipeline and Excel student/employee roster import. Two-phase preview+commit flow."),
          appRow("employees", GRAY_DARK, GRAY_LIGHT, "Biometric logs, daily attendance summaries, absence justifications, and salary deductions for non-teaching staff."),
        ]
      }),

      spacer(),
      h2("2.2  The request cycle"),
      para("Every user action follows the same path:"),
      spacer(),

      bullet([bold("Browser", BLUE_DARK), txt(" sends an HTTP request (GET for pages, POST/PATCH for actions).")]),
      bullet([bold("URL router", BLUE_DARK), txt(" (config/urls.py) matches the path and dispatches to the correct view.")]),
      bullet([bold("View", BLUE_DARK), txt(" checks authentication, validates input via a serializer or form, then calls a service function.")]),
      bullet([bold("Service layer", BLUE_DARK), txt(" executes the business logic — queries the database, enforces rules, and returns a result.")]),
      bullet([bold("View", BLUE_DARK), txt(" wraps the result in an HTTP response: either a rendered HTML template (for page views) or JSON (for API endpoints).")]),
      bullet([bold("Browser", BLUE_DARK), txt(" receives the response. Alpine.js updates the DOM without a full page reload for real-time features like QR live stats.")]),

      spacer(),
      infoBox("Two types of views:", "Template views render full HTML pages (server-side rendering). API views return JSON consumed by Alpine.js on the same page. Both coexist in the same Django app.", TEAL_LIGHT, TEAL),
      spacer(),

      h2("2.3  Technology stack"),
      spacer(),
      dataTable([
        twoCol("Django 4.x", "Web framework. Handles routing, ORM, migrations, admin, auth, i18n.", 3000),
        twoCol("PostgreSQL", "Database. Chosen for partial unique constraints, check constraints, and deferred triggers needed by the marks system.", 3000),
        twoCol("Django REST Framework", "Builds the JSON API endpoints that Alpine.js calls for real-time updates.", 3000),
        twoCol("Alpine.js", "Lightweight (15 KB) reactive JavaScript. Replaces Vue/React for the interactive QR panel, live stats, and session lists.", 3000),
        twoCol("Tailwind CSS", "Utility-first CSS framework compiled via the django-tailwind plugin.", 3000),
        twoCol("django-apscheduler", "Runs nightly background jobs: session auto-close, attendance aggregation, salary deductions.", 3000),
        twoCol("python-decouple", "Reads secrets (SECRET_KEY, database URL) from a .env file, keeping them out of source code.", 3000),
      ], [3000, 6026]),
      spacer(),

      pageBreak(),

      // ══════════════════════════════════════
      // 3. USER ROLES
      // ══════════════════════════════════════
      h1("3. User Roles and Permissions"),

      para("The system has five roles, all stored on the same CustomUser model via a role field. Each role sees a different dashboard and has access to different features."),
      spacer(),

      dataTable([
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 1600, type: WidthType.DXA }, shading: { fill: BLUE_DARK, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("Role", WHITE)] })] }),
          new TableCell({ borders: allBorders, width: { size: 2200, type: WidthType.DXA }, shading: { fill: BLUE_DARK, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("Dashboard", WHITE)] })] }),
          new TableCell({ borders: allBorders, width: { size: 5226, type: WidthType.DXA }, shading: { fill: BLUE_DARK, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("Key capabilities", WHITE)] })] }),
        ]}),
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 1600, type: WidthType.DXA }, shading: { fill: TEAL_LIGHT, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("STUDENT", TEAL)] })] }),
          new TableCell({ borders: allBorders, width: { size: 2200, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Student portal")] })] }),
          new TableCell({ borders: allBorders, width: { size: 5226, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Scan QR codes to record attendance. View personal absence status per course. Submit absence justifications with supporting documents. View published marks and announcements.")] })] }),
        ]}),
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 1600, type: WidthType.DXA }, shading: { fill: BLUE_LIGHT, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("TEACHER", BLUE_MID)] })] }),
          new TableCell({ borders: allBorders, width: { size: 2200, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Teacher dashboard")] })] }),
          new TableCell({ borders: allBorders, width: { size: 5226, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Display QR codes for TD/TP sessions. See live attendance as students scan. View student attendance rosters. Create mark sheets and announcements. Track at-risk students.")] })] }),
        ]}),
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 1600, type: WidthType.DXA }, shading: { fill: PURPLE_LIGHT, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("DEPT_HEAD", PURPLE)] })] }),
          new TableCell({ borders: allBorders, width: { size: 2200, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Department dashboard")] })] }),
          new TableCell({ borders: allBorders, width: { size: 5226, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("All teacher capabilities, plus: review justification queue, approve/reject student absence justifications, view teacher absence log, access department-wide analytics.")] })] }),
        ]}),
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 1600, type: WidthType.DXA }, shading: { fill: AMBER_LIGHT, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("ADMIN", AMBER)] })] }),
          new TableCell({ borders: allBorders, width: { size: 2200, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Full analytics dashboard")] })] }),
          new TableCell({ borders: allBorders, width: { size: 5226, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Full access to everything: user management, FET import, timetable management, all attendance data, salary deductions, and system configuration.")] })] }),
        ]}),
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 1600, type: WidthType.DXA }, shading: { fill: GRAY_LIGHT, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("EMPLOYEE", GRAY_DARK)] })] }),
          new TableCell({ borders: allBorders, width: { size: 2200, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Employee self-dashboard")] })] }),
          new TableCell({ borders: allBorders, width: { size: 5226, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("View own attendance history from fingerprint device. Submit absence justifications within 72 hours. See salary deduction history. Cannot access any academic features.")] })] }),
        ]}),
      ], [1600, 2200, 5226]),
      spacer(),

      pageBreak(),

      // ══════════════════════════════════════
      // 4. ACADEMIC STRUCTURE
      // ══════════════════════════════════════
      h1("4. Academic Structure (LMD Hierarchy)"),

      para("The entire system is organized around the Algerian LMD academic hierarchy. Understanding this structure is key to understanding how every feature works."),
      spacer(),

      h2("4.1  The hierarchy"),
      bullet([bold("Department", BLUE_DARK), txt(" — The top-level unit. E.g. \"Computer Science\". Owned by a Department Head. Contains levels, specialties, and teachers.")]),
      bullet([bold("Level", BLUE_DARK), txt(" — An academic year within a department: L1, L2, L3 (Licence), M1, M2 (Master). Each level covers two semesters.")]),
      bullet([bold("Specialty", BLUE_DARK), txt(" — An optional specialization within a level (e.g. L3 splits into ISIL and SI). Levels with no specialties (L1, L2) are unsplit.")]),
      bullet([bold("Course", BLUE_DARK), txt(" — A subject taught at a specific level (+ optional specialty) in a specific semester. Has flags: has_td and has_tp.")]),
      bullet([bold("Section", BLUE_DARK), txt(" — TD-level subdivision of a cohort. E.g. L2 is split into Section A and Section B.")]),
      bullet([bold("Group", BLUE_DARK), txt(" — TP-level subdivision of a section. E.g. Section A is split into Group 1 and Group 2.")]),
      spacer(),

      infoBox("Example:", "L3 Computer Science \u2192 ISIL specialty \u2192 Course \"Algorithmique\" (has_td=True, has_tp=True) \u2192 Section 1 \u2192 Group 1. Student A is in Section 1 / Group 1 and is automatically enrolled in Algorithmique.", PURPLE_LIGHT, PURPLE),
      spacer(),

      h2("4.2  Semester numbering"),
      para("Course semesters are numbered absolutely across the full cycle:"),
      dataTable([
        twoCol("L1", "Semester 1 (first half of year), Semester 2 (second half)", 1800),
        twoCol("L2", "Semester 3, Semester 4", 1800),
        twoCol("L3", "Semester 5, Semester 6", 1800),
        twoCol("M1", "Semester 1, Semester 2 (Master cycle resets)", 1800),
        twoCol("M2", "Semester 3, Semester 4", 1800),
      ], [1800, 7226]),
      spacer(),

      h2("4.3  Automatic enrollment"),
      para("When a student is assigned to a level and specialty, the system automatically creates Enrollment rows linking them to every active course at that level/specialty. This happens via a Django post_save signal on StudentProfile. The same signal runs in reverse when a new Course is created — all matching students are enrolled immediately. Enrollment rows are never deleted; they are set to is_active=False if a course is retired, preserving all historical attendance data."),
      spacer(),

      pageBreak(),

      // ══════════════════════════════════════
      // 5. QR ATTENDANCE
      // ══════════════════════════════════════
      h1("5. QR Code Attendance System"),

      para("This is the most technically interesting part of the project. Attendance is 100% QR-code based for TD and TP sessions. There is no manual roll call."),
      spacer(),

      h2("5.1  Why only TD and TP, not COURS?"),
      para("COURS (lecture) sessions have 80+ students in an amphitheater. Taking individual attendance for that many students is impractical and not required by Algerian regulations. TD and TP sessions are smaller (15-40 students) and are where individual attendance matters legally."),
      spacer(),

      h2("5.2  Step-by-step: how a QR session works"),
      spacer(),

      new Paragraph({ numbering: { reference: "numbers", level: 0 }, spacing: { before: 60, after: 60 },
        children: [bold("Teacher opens the QR page", BLUE_DARK), txt(" at /attendance/qr/. The page lists all their TD/TP sessions for the current week, fetched from /api/attendance/qr/my-sessions/.")]
      }),
      new Paragraph({ numbering: { reference: "numbers", level: 0 }, spacing: { before: 60, after: 60 },
        children: [bold("Teacher selects a session.", BLUE_DARK), txt(" The frontend calls POST /api/attendance/qr/generate/<session_id>/ to get a fresh token.")]
      }),
      new Paragraph({ numbering: { reference: "numbers", level: 0 }, spacing: { before: 60, after: 60 },
        children: [bold("Server generates the token.", BLUE_DARK), txt(" The token format is: random_hex_16 + \".\" + HMAC_SHA256. The HMAC is computed over the random part, session ID, and expiry time using Django's SECRET_KEY. This prevents forgery.")]
      }),
      new Paragraph({ numbering: { reference: "numbers", level: 0 }, spacing: { before: 60, after: 60 },
        children: [bold("QR code is displayed.", BLUE_DARK), txt(" The token is encoded into a QR code using the jsQR library. The code rotates every 30 seconds — a new token is generated automatically.")]
      }),
      new Paragraph({ numbering: { reference: "numbers", level: 0 }, spacing: { before: 60, after: 60 },
        children: [bold("Student scans the QR.", BLUE_DARK), txt(" Their phone camera opens /attendance/scan/go/?token=..., which redirects to the scan page. The page auto-submits the token.")]
      }),
      new Paragraph({ numbering: { reference: "numbers", level: 0 }, spacing: { before: 60, after: 60 },
        children: [bold("Server validates the scan.", BLUE_DARK), txt(" POST /api/attendance/qr/scan/ checks: (1) HMAC signature valid, (2) token not expired, (3) token not revoked, (4) student enrolled in this course, (5) student in correct section/group, (6) not already scanned.")]
      }),
      new Paragraph({ numbering: { reference: "numbers", level: 0 }, spacing: { before: 60, after: 60 },
        children: [bold("Attendance recorded.", BLUE_DARK), txt(" AttendanceRecord(status=PRESENT) is created. The live stats panel on the teacher's screen updates within 5 seconds via GET /api/attendance/qr/live-stats/<session_id>/.")]
      }),
      spacer(),

      h2("5.3  Security: how forgery is prevented"),
      spacer(),
      bullet([bold("Token signing:", BLUE_DARK), txt(" The HMAC covers session_id and expiry. A student cannot change the session_id — the HMAC verification would fail.")]),
      bullet([bold("30-second expiry:", BLUE_DARK), txt(" Even if a student screenshots the QR code, it is invalid after 30 seconds.")]),
      bullet([bold("Student identity:", BLUE_DARK), txt(" The scan endpoint uses request.user — a student can only mark themselves. They cannot mark a friend.")]),
      bullet([bold("Enrollment check:", BLUE_DARK), txt(" Even with a valid token, a student from a different section or group cannot record attendance for this session.")]),
      bullet([bold("Duplicate prevention:", BLUE_DARK), txt(" A unique database constraint on (student, session) prevents double-scanning, even under race conditions.")]),
      bullet([bold("Timing attack protection:", BLUE_DARK), txt(" hmac.compare_digest() is used for signature comparison, preventing timing-based attacks.")]),
      spacer(),

      h2("5.4  Absence rules and exam eligibility"),
      para("Algerian regulations exclude students from final exams if they exceed absence thresholds. The system enforces:"),
      spacer(),
      dataTable([
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 3000, type: WidthType.DXA }, shading: { fill: BLUE_DARK, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("State", WHITE)] })] }),
          new TableCell({ borders: allBorders, width: { size: 6026, type: WidthType.DXA }, shading: { fill: BLUE_DARK, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("Condition", WHITE)] })] }),
        ]}),
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 3000, type: WidthType.DXA }, shading: { fill: TEAL_LIGHT, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("NORMAL", TEAL)] })] }),
          new TableCell({ borders: allBorders, width: { size: 6026, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Below warning thresholds. No action needed.")] })] }),
        ]}),
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 3000, type: WidthType.DXA }, shading: { fill: AMBER_LIGHT, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("WARNING", AMBER)] })] }),
          new TableCell({ borders: allBorders, width: { size: 6026, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("2+ unjustified OR 4+ total absences. Student is warned.")] })] }),
        ]}),
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 3000, type: WidthType.DXA }, shading: { fill: RED_LIGHT, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("EXCLUDED", RED_DARK)] })] }),
          new TableCell({ borders: allBorders, width: { size: 6026, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("3+ unjustified OR 5+ total absences. Student cannot sit the final exam for this course.")] })] }),
        ]}),
      ], [3000, 6026]),
      spacer(),
      infoBox("Critical design choice:", "The EXCLUDED state is NEVER stored in the database. It is always re-computed from AttendanceRecord + AbsenceJustification data. This means if a justification is approved retroactively, the student's status updates immediately without any migration or data fix.", AMBER_LIGHT, AMBER),
      spacer(),

      h2("5.5  Absence justification workflow"),
      spacer(),
      bullet([bold("Student", BLUE_DARK), txt(" submits a justification for an ABSENT record, with an optional document upload (medical certificate, etc.). Status = PENDING.")]),
      bullet([bold("Department Head / Admin", BLUE_DARK), txt(" reviews the justification queue at /attendance/justifications/.")]),
      bullet([bold("On APPROVE:", BLUE_DARK), txt(" The absence is counted as justified. The student's exclusion counter decreases. If they were EXCLUDED, they may revert to WARNING.")]),
      bullet([bold("On REJECT:", BLUE_DARK), txt(" The absence stays unjustified. No change to status.")]),
      bullet([bold("Teacher justifications", BLUE_DARK), txt(" also exist — when a session was auto-closed with teacher_absent=True, the teacher can submit a justification for their absence.")]),
      spacer(),

      pageBreak(),

      // ══════════════════════════════════════
      // 6. TIMETABLE AND SESSIONS
      // ══════════════════════════════════════
      h1("6. Timetable Management"),

      h2("6.1  How the timetable works"),
      para("The scheduling app has two key models:"),
      spacer(),
      bullet([bold("Timetable:", BLUE_DARK), txt(" A single scheduled class — who teaches what, where, and when. Each Timetable row represents one occurrence of a session on a specific date.")]),
      bullet([bold("Session:", BLUE_DARK), txt(" A one-to-one companion to Timetable. Carries the attendance_submitted flag, auto_closed flag, and teacher_absent flag. AttendanceRecord rows link to Session, not Timetable.")]),
      spacer(),
      para("Each Timetable entry specifies: course, session_type (COURS/TD/TP), section, group (for TD/TP), classroom, teacher, date, start_time, and end_time."),
      spacer(),

      h2("6.2  Conflict detection"),
      para("Timetable.clean() runs three conflict checks before any entry is saved:"),
      bullet([bold("Room conflict:", BLUE_DARK), txt(" Cannot have two sessions in the same room at the same time.")]),
      bullet([bold("Teacher conflict:", BLUE_DARK), txt(" Cannot have the same teacher teaching two sessions at the same time.")]),
      bullet([bold("Cohort conflict:", BLUE_DARK), txt(" A COURS blocks everything else for the same course. A TD/TP session blocks another TD/TP for the same group at the same time.")]),
      spacer(),

      h2("6.3  FET XML import"),
      para("Dean's offices in Algeria use FET (Free Timetabling Software) to build weekly timetables. The ingestion app imports FET XML files in a two-phase flow:"),
      spacer(),
      bullet([bold("Phase 1 — Preview (build_fet_plan):", BLUE_DARK), txt(" Parses the XML, resolves teachers/rooms/cohorts against existing DB records, plans every entity to create or match, and returns a diff report. No database writes.")]),
      bullet([bold("Phase 2 — Commit (apply_fet_plan):", BLUE_DARK), txt(" Operator reviews the preview and clicks commit. The plan is applied inside a single database transaction. If anything fails, the whole import is rolled back.")]),
      spacer(),
      para("The import creates one Timetable row per session per week across the full semester. For a 14-week semester with 200 weekly activities, this creates 2,800 Timetable rows and 2,800 Session rows in one transaction."),
      spacer(),
      infoBox("Re-import safety:", "If a re-import is attempted and any session in the date window already has attendance data, the import is blocked unless force=True is passed. This prevents accidental deletion of attendance records.", RED_LIGHT, RED_DARK),
      spacer(),

      h2("6.4  Auto-close of sessions"),
      para("A nightly scheduled job (close_ended_sessions) runs after midnight. It finds all sessions whose scheduled end time has passed but were never submitted. For each:"),
      bullet([txt("If attendance records exist: the session is marked auto_closed=True.")]),
      bullet([txt("If zero records exist: session is marked teacher_absent=True AND a TeacherPunctualityLog entry is created automatically — even without any human action.")]),
      spacer(),

      pageBreak(),

      // ══════════════════════════════════════
      // 7. MARKS SYSTEM
      // ══════════════════════════════════════
      h1("7. Marks and Tasks System"),

      h2("7.1  Two task types"),
      para("The Task model supports two types:"),
      spacer(),
      bullet([bold("ANNOUNCEMENT:", BLUE_DARK), txt(" Teacher posts information to students. Can target all enrolled students, a specific section, or a specific group. Students see it when published.")]),
      bullet([bold("MARKS:", BLUE_DARK), txt(" A graded evaluation. Must have N MarkComponent children that sum to 20 points (the Algerian grading standard). Each student gets a TaskCompletion row with ComponentScore children.")]),
      spacer(),

      h2("7.2  How the marks structure works"),
      para("Example: Teacher creates a MARKS task for \"DS1\" in Algorithmique, targeting Section 1 (TD session type). They define components:"),
      bullet([txt("\"Exercice 1\" — max 8 points")]),
      bullet([txt("\"Exercice 2\" — max 8 points")]),
      bullet([txt("\"Redaction\" — max 4 points")]),
      bullet([txt("Total = 20 points (enforced by database constraint)")]),
      spacer(),
      para("For each student in Section 1, the teacher creates a TaskCompletion, then enters ComponentScore rows. The final_score property sums the component scores on the fly — it is never stored. Marks stay invisible to students until is_published=True."),
      spacer(),

      infoBox("Design principle:", "final_score is a computed Python property, not a database column. This means changing a component score always reflects immediately, with no risk of stale stored values.", TEAL_LIGHT, TEAL),
      spacer(),

      pageBreak(),

      // ══════════════════════════════════════
      // 8. EMPLOYEE ATTENDANCE
      // ══════════════════════════════════════
      h1("8. Employee Attendance and Salary System"),

      para("Non-teaching staff (administrative employees, guards) are tracked via a biometric fingerprint device, completely separate from the student attendance system."),
      spacer(),

      h2("8.1  Biometric data flow"),
      bullet([bold("Device push:", BLUE_DARK), txt(" The fingerprint machine sends raw check-in/check-out events to POST /api/employees/biometric/ingest/ as BiometricLog rows. No business logic at this stage.")]),
      bullet([bold("Nightly aggregation:", BLUE_DARK), txt(" The aggregate_employee_attendance job computes a DailyEmployeeAttendanceSummary per employee per day: first check-in, last check-out, worked minutes, late minutes, is_absent.")]),
      bullet([bold("Deduction job:", BLUE_DARK), txt(" The apply_salary_deductions job runs after aggregation. Finds absent days where the 72-hour window has closed and no approved justification exists. Creates SalaryDeduction(amount = monthly_salary / 30).")]),
      spacer(),

      h2("8.2  The 72-hour justification window"),
      para("After an absence, employees have exactly 72 hours to submit a justification. This is enforced in EmployeeAbsenceJustification.clean() — submissions older than 72 hours are rejected. If an admin approves a late justification anyway, they can also manually waive the associated SalaryDeduction."),
      spacer(),

      h2("8.3  Guards vs regular employees"),
      dataTable([
        twoCol("Regular employee", "Fixed schedule: morning 08:00-12:00, afternoon 13:00-16:30. Absence computed from BiometricLog gaps during these windows.", 3000),
        twoCol("Guard", "Shift-based schedule stored in EmployeeShift (8-hour shifts between 06:00-22:00). Each guard's shift is defined per day.", 3000),
      ], [3000, 6026]),
      spacer(),

      pageBreak(),

      // ══════════════════════════════════════
      // 9. DASHBOARDS AND ANALYTICS
      // ══════════════════════════════════════
      h1("9. Dashboards and Analytics"),

      para("The analytics app aggregates data from all other apps. It owns no models — it only queries them. Each role gets a tailored dashboard:"),
      spacer(),

      h2("9.1  Student dashboard"),
      bullet([txt("Per-course attendance breakdown (present, absent, justified, unjustified).")]),
      bullet([txt("Absence state for each course: NORMAL / WARNING / EXCLUDED.")]),
      bullet([txt("Published marks and announcements from teachers.")]),
      bullet([txt("List of pending and reviewed justifications.")]),
      spacer(),

      h2("9.2  Teacher dashboard"),
      para("Server-side rendered on first load with four KPI cards:"),
      bullet([bold("Sessions today:", BLUE_DARK), txt(" How many sessions this teacher has scheduled for today.")]),
      bullet([bold("Total students:", BLUE_DARK), txt(" Unique students enrolled across all the teacher's courses.")]),
      bullet([bold("Attendance rate:", BLUE_DARK), txt(" Percentage of PRESENT records vs total records across all sessions taken.")]),
      bullet([bold("At-risk students:", BLUE_DARK), txt(" Students at or above the WARNING threshold. Computed via a single bulk SQL query — not a Python loop per student.")]),
      spacer(),
      para("Charts (weekly attendance trend, per-course breakdown) are loaded asynchronously by Alpine.js after the page renders."),
      spacer(),

      h2("9.3  Department Head / Admin dashboard"),
      para("Scoped to the department head's own department. Shows department-wide attendance rates, teacher absence summaries, and at-risk student counts across all courses. Admin sees all departments."),
      spacer(),

      pageBreak(),

      // ══════════════════════════════════════
      // 10. DATA IMPORT
      // ══════════════════════════════════════
      h1("10. Data Import Pipelines"),

      h2("10.1  FET timetable import (main pipeline)"),
      para("FET (Free Timetabling Software) is the tool used by Algerian university deans to build schedules each semester. The ingestion app can import any FET XML file. The import handles:"),
      bullet([txt("Matching or creating teachers from FET activity names")]),
      bullet([txt("Matching or creating classrooms")]),
      bullet([txt("Resolving FET cohort names (e.g. \"3\u00b0 Ann\u00e9e Informatique ISIL\") to Level + Specialty")]),
      bullet([txt("Building the section/group structure from FET group hierarchies")]),
      bullet([txt("Creating courses with correct has_td/has_tp flags")]),
      bullet([txt("Materializing one Timetable + Session row per week per activity (14 weeks = 14 rows per pattern)")]),
      spacer(),

      h2("10.2  Student roster import"),
      para("Students can be bulk-imported from Excel (XLSX) files. The parser reads each row and maps it to Level, Specialty, Section, and Group. The 7-groups-per-section convention (groups 1-7 go to Section 1, groups 8-14 to Section 2) is shared between the student import and FET import, so group numbers match between both systems."),
      spacer(),

      h2("10.3  Preview + commit flow"),
      para("Both import types use a two-phase flow: a preview step that shows exactly what will be created/matched/skipped, followed by a commit step that applies everything in a single database transaction. If any step fails, the entire transaction is rolled back — no partial imports."),
      spacer(),

      pageBreak(),

      // ══════════════════════════════════════
      // 11. INTERNATIONALIZATION
      // ══════════════════════════════════════
      h1("11. Multilingual Support (Arabic + English)"),

      para("The system supports Arabic and English using Django's built-in internationalization framework:"),
      spacer(),
      bullet([bold("URL prefixes:", BLUE_DARK), txt(" All URLs are wrapped in i18n_patterns(). English is the default (no prefix). Arabic pages are served under /ar/.")]),
      bullet([bold("Translation strings:", BLUE_DARK), txt(" All user-facing text uses gettext_lazy(_(\"\u2026\")) throughout models, views, and templates.")]),
      bullet([bold("Locale middleware:", BLUE_DARK), txt(" LocaleMiddleware (between SessionMiddleware and CommonMiddleware) detects the user's preferred language from the URL prefix, session, or Accept-Language header.")]),
      bullet([bold("Locale files:", BLUE_DARK), txt(" .po files in the locale/ directory contain Arabic translations, compiled to .mo files with django compilemessages.")]),
      bullet([bold("Timezone:", BLUE_DARK), txt(" TIME_ZONE = \"Africa/Algiers\" (UTC+1). All stored datetimes are UTC; displayed times are converted to local time via timezone.localtime().")]),
      spacer(),

      pageBreak(),

      // ══════════════════════════════════════
      // 12. BACKGROUND JOBS
      // ══════════════════════════════════════
      h1("12. Background Jobs"),

      para("django-apscheduler runs scheduled Python functions without a separate task queue like Celery. Jobs are registered in employees/scheduler.py and run inside the Django process."),
      spacer(),

      dataTable([
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 3000, type: WidthType.DXA }, shading: { fill: BLUE_DARK, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("Job", WHITE)] })] }),
          new TableCell({ borders: allBorders, width: { size: 1800, type: WidthType.DXA }, shading: { fill: BLUE_DARK, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("Schedule", WHITE)] })] }),
          new TableCell({ borders: allBorders, width: { size: 4226, type: WidthType.DXA }, shading: { fill: BLUE_DARK, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("What it does", WHITE)] })] }),
        ]}),
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 3000, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [mono("close_ended_sessions")] })] }),
          new TableCell({ borders: allBorders, width: { size: 1800, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Every 30 min")] })] }),
          new TableCell({ borders: allBorders, width: { size: 4226, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Auto-closes sessions past end time. Sets teacher_absent if zero records.")] })] }),
        ]}),
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 3000, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [mono("aggregate_employee_attendance")] })] }),
          new TableCell({ borders: allBorders, width: { size: 1800, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Nightly 23:59")] })] }),
          new TableCell({ borders: allBorders, width: { size: 4226, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Computes DailyEmployeeAttendanceSummary from BiometricLog data.")] })] }),
        ]}),
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 3000, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [mono("apply_salary_deductions")] })] }),
          new TableCell({ borders: allBorders, width: { size: 1800, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Nightly 00:30")] })] }),
          new TableCell({ borders: allBorders, width: { size: 4226, type: WidthType.DXA }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [txt("Creates SalaryDeduction rows for absences past 72-hour window with no approved justification.")] })] }),
        ]}),
      ], [3000, 1800, 4226]),
      spacer(),

      pageBreak(),

      // ══════════════════════════════════════
      // 13. KEY DESIGN DECISIONS
      // ══════════════════════════════════════
      h1("13. Key Design Decisions and Why"),

      h2("Why is EXCLUDED state never stored?"),
      para("Storing it would require updating it every time a justification changes. By computing it on demand from raw records, the system stays consistent automatically. Approving a justification today instantly changes a student from EXCLUDED to WARNING — no cron job, no migration needed."),
      spacer(),

      h2("Why is final_score a computed property and not a database column?"),
      para("If a teacher changes a component score, a stored final_score would be stale until recalculated. The computed property always reflects the current component scores with zero risk of inconsistency."),
      spacer(),

      h2("Why use a monolith instead of microservices?"),
      para("A university system needs complex cross-app queries (e.g. \"get enrolled students for this timetable session, filtered by section, with their absence state\"). In a monolith these are single SQL JOINs. In microservices they would require multiple API calls and manual consistency management. The monolith is the right choice for this scale and complexity."),
      spacer(),

      h2("Why is Timetable.teacher denormalized from Course.teacher?"),
      para("TD and TP sessions are often taught by a different teacher than the course's responsable de matiere (who gives the lectures). A TD group might have a different teacher for each section. Storing teacher on Timetable allows this flexibility while still enabling fast conflict detection queries without joining through Course."),
      spacer(),

      h2("Why no Celery for background jobs?"),
      para("django-apscheduler runs jobs inside the Django process — no Redis, no separate worker process, no message queue. For this system's scale (nightly jobs, not high-frequency tasks), this is sufficient and dramatically simpler to deploy and maintain."),
      spacer(),

      h2("How are N+1 query problems avoided?"),
      para("Three techniques: (1) select_related() on all FK chains in service queries. (2) Bulk queries in get_teacher_week_sessions() — enrolled counts are batched by (course, section, group) key, so the teacher's full week is fetched in 3-4 queries, not N queries per session. (3) Subquery annotations with Exists(OuterRef()) replace per-row justified checks with a single annotated queryset."),
      spacer(),

      pageBreak(),

      // ══════════════════════════════════════
      // 14. URL MAP
      // ══════════════════════════════════════
      h1("14. URL Structure (Quick Reference)"),

      dataTable([
        new TableRow({ children: [
          new TableCell({ borders: allBorders, width: { size: 4000, type: WidthType.DXA }, shading: { fill: BLUE_DARK, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("URL", WHITE)] })] }),
          new TableCell({ borders: allBorders, width: { size: 5026, type: WidthType.DXA }, shading: { fill: BLUE_DARK, type: ShadingType.CLEAR }, margins: { top: 80, bottom: 80, left: 120, right: 120 }, children: [new Paragraph({ children: [bold("Purpose", WHITE)] })] }),
        ]}),
        twoCol("/analytics/", "Redirects each user to their role-appropriate dashboard.", 4000),
        twoCol("/attendance/qr/", "Teacher: QR attendance page (shows this week's TD/TP sessions).", 4000),
        twoCol("/attendance/qr/<id>/", "Teacher: opens QR for a specific session directly.", 4000),
        twoCol("/attendance/scan/", "Student: camera-based QR scan page.", 4000),
        twoCol("/attendance/scan/go/?token=...", "Student: phone-native QR scan entry point (auto-submits).", 4000),
        twoCol("/attendance/my-status/", "Student: view own absence status per course.", 4000),
        twoCol("/attendance/justifications/", "Dept Head: review justification queue.", 4000),
        twoCol("/attendance/my-justifications/", "Student: see own submitted justifications.", 4000),
        twoCol("/attendance/students/", "Teacher: browse enrolled students per course.", 4000),
        twoCol("/api/attendance/qr/generate/<id>/", "API: generate fresh QR token (POST).", 4000),
        twoCol("/api/attendance/qr/scan/", "API: student scans QR token (POST).", 4000),
        twoCol("/api/attendance/qr/live-stats/<id>/", "API: real-time attendance count (GET, 5s cache).", 4000),
        twoCol("/api/attendance/qr/my-sessions/", "API: teacher's current week sessions (GET).", 4000),
        twoCol("/api/analytics/teacher/stats/", "API: teacher dashboard KPI cards.", 4000),
        twoCol("/ingestion/upload/", "Admin: upload FET XML or student XLSX.", 4000),
        twoCol("/my-attendance/", "Employee: own biometric attendance dashboard.", 4000),
      ], [4000, 5026]),
      spacer(),

      pageBreak(),

      // ══════════════════════════════════════
      // 15. SUMMARY
      // ══════════════════════════════════════
      h1("15. Summary"),

      para("The Faculty Management System solves a real problem in Algerian universities: fragmented, paper-based academic administration. It replaces:"),
      spacer(),
      bullet([txt("Paper attendance sheets \u2192 QR-code scanning with real-time updates")]),
      bullet([txt("Manual absence tracking \u2192 Automated rule engine with exam eligibility computation")]),
      bullet([txt("Excel roster management \u2192 Bulk import with preview, validation, and conflict detection")]),
      bullet([txt("Paper marks sheets \u2192 Structured digital marks with component scoring")]),
      bullet([txt("Manual salary deduction calculations \u2192 Automated biometric-based deduction pipeline")]),
      spacer(),

      para("The system is designed around three principles:"),
      spacer(),
      bullet([bold("Correctness over convenience:", BLUE_DARK), txt(" The database schema enforces every business rule — unique constraints, check constraints, foreign key constraints. The application cannot create invalid data.")]),
      bullet([bold("Computed states, not stored states:", BLUE_DARK), txt(" EXCLUDED status, final_score, absence rates are always calculated from raw data. No stale cached values.")]),
      bullet([bold("Service layer isolation:", BLUE_DARK), txt(" Business logic lives in service functions, not in views. This makes it testable, reusable, and easy to change without touching the HTTP layer.")]),
      spacer(),
      spacer(),

      new Paragraph({
        alignment: AlignmentType.CENTER,
        border: { top: { style: BorderStyle.SINGLE, size: 4, color: BLUE_MID, space: 8 } },
        spacing: { before: 160, after: 0 },
        children: [new TextRun({ text: "Faculty Management System \u2014 Full Technical Documentation", font: "Arial", size: 20, color: GRAY_DARK, italics: true })]
      }),
    ]
  }]
});

Packer.toBuffer(doc).then(buffer => {
  fs.writeFileSync('/mnt/user-data/outputs/faculty_system_explanation.docx', buffer);
  console.log('Done!');
}).catch(err => { console.error(err); process.exit(1); });