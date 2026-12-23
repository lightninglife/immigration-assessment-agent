"use strict";

let currentCaseId = null;

async function loadAssessmentHistory() {
  if (!currentCaseId) return;

  const caseId = currentCaseId;
  const data = await api(
    `/v1/workspace/cases/${encodeURIComponent(caseId)}/assessments`
  );

  if (caseId !== currentCaseId) return;

  const container = element("assessment-history");
  container.replaceChildren();

  const items = data.items || [];

  if (!items.length) {
    container.textContent = "No assessments yet.";
    return;
  }

  for (const item of items) {
    const section = document.createElement("section");
    section.className = "assessment-item";

    const title = document.createElement("h4");
    title.textContent = `Assessment ${item.id}`;
    section.append(title);

    const status = document.createElement("p");
    status.textContent =
      `Created: ${item.created_at} | Freshness: ${item.freshness || "unknown"}`;
    section.append(status);

    const summary = document.createElement("div");
    summary.className = "assessment-summary";

    const assessment = item.assessment || {};
    const programs = assessment.programs || {};

    for (const key of ["cec", "fsw"]) {
      const program = programs[key] || {};
      const line = document.createElement("p");
      line.textContent =
        `${key.toUpperCase()}: ${program.result || "Unknown"}`;
      summary.append(line);
    }

    const overall = document.createElement("p");
    overall.textContent =
      `Overall: ${assessment.overall_status || "Unknown"}`;
    summary.append(overall);

    section.append(summary);

    const details = document.createElement("details");
    const label = document.createElement("summary");
    label.textContent = "View complete assessment JSON";

    const output = document.createElement("pre");
    output.textContent = JSON.stringify(item, null, 2);

    details.append(label, output);
    section.append(details);

    const reviewButton = document.createElement("button");
    reviewButton.type = "button";
    reviewButton.textContent = "View reviews";
    reviewButton.addEventListener("click", () => {
      loadReviews(item.id, section)
        .catch(error => showMessage(error.message));
    });
    section.append(reviewButton);

    const draftButton = document.createElement("button");
    draftButton.type = "button";
    draftButton.textContent = "Create review draft";
    draftButton.addEventListener("click", async () => {
      draftButton.disabled = true;
      try {
        await api(
          `/v1/workspace/cases/${encodeURIComponent(currentCaseId)}` +
          `/assessments/${encodeURIComponent(item.id)}/reviews`,
          {
            method: "POST",
            body: JSON.stringify({reviewer_notes: ""})
          }
        );
        showMessage("Review draft created");
        await loadReviews(item.id, section);
      } catch (error) {
        showMessage(error.message);
      } finally {
        draftButton.disabled = false;
      }
    });
    section.append(draftButton);

    container.append(section);
  }
}

element("run-assessment").addEventListener("click", async event => {
  if (!currentCaseId) return;

  const button = event.currentTarget;
  button.disabled = true;

  try {
    const caseId = currentCaseId;
    const result = await api(
      `/v1/workspace/cases/${encodeURIComponent(caseId)}/assessments`,
      {method: "POST"}
    );

    showMessage(`Assessment created: ${result.id}`);
    await loadAssessmentHistory();
  } catch (error) {
    showMessage(error.message);
  } finally {
    button.disabled = false;
  }
});

element("refresh-assessments").addEventListener("click", async () => {
  try {
    await loadAssessmentHistory();
    showMessage("Assessment history refreshed");
  } catch (error) {
    showMessage(error.message);
  }
});

const originalOpenCase = openCase;

openCase = async function(caseId) {
  currentCaseId = null;
  element("assessment-history").replaceChildren();

  await originalOpenCase(caseId);
  currentCaseId = caseId;

  await loadAssessmentHistory();
};

async function loadReviews(assessmentId, section) {
  if (!currentCaseId) return;

  const data = await api(
    `/v1/workspace/cases/${encodeURIComponent(currentCaseId)}` +
    `/assessments/${encodeURIComponent(assessmentId)}/reviews`
  );

  let output = section.querySelector(".review-history");

  if (!output) {
    output = document.createElement("pre");
    output.className = "review-history";
    section.append(output);
  }

  output.textContent = JSON.stringify(data, null, 2);
}
