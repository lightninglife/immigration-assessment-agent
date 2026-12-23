"use strict";

let accessToken = null;

const element = id => document.getElementById(id);

function showMessage(text) {
  element("message").textContent = text;
}

function clearSession() {
  accessToken = null;
  element("workspace").hidden = true;
  element("login-panel").hidden = false;
  element("password").value = "";
  element("identity").textContent = "";
}

async function api(path, options = {}) {
  const headers = {
    Accept: "application/json",
    ...options.headers
  };

  if (accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }

  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  const response = await fetch(path, {
    ...options,
    headers,
    cache: "no-store"
  });

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    if (response.status === 401 && accessToken) {
      clearSession();
    }
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : `Request failed: ${response.status}`
    );
  }

  return data;
}

element("login-form").addEventListener("submit", async event => {
  event.preventDefault();

  const button = event.submitter;
  button.disabled = true;

  try {
    const result = await api("/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({
        username: element("username").value,
        password: element("password").value
      })
    });

    accessToken = result.access_token;
    element("password").value = "";

    const identity = await api("/v1/auth/me");

    element("identity").textContent =
      `${identity.username} (${identity.role})`;

    element("login-panel").hidden = true;
    element("workspace").hidden = false;
    showMessage("Signed in successfully");
    await loadCases();
  } catch (error) {
    clearSession();
    showMessage(error.message);
  } finally {
    button.disabled = false;
  }
});

element("logout").addEventListener("click", async () => {
  try {
    await api("/v1/auth/logout", {method: "POST"});
    showMessage("Signed out");
  } catch (error) {
    showMessage(`Sign-out request failed: ${error.message}`);
  } finally {
    clearSession();
  }
});

async function loadCases() {
  const data = await api("/v1/workspace/cases");
  const container = element("cases");
  container.replaceChildren();

  for (const item of data.items || []) {
    const row = document.createElement("div");
    row.className = "case-item";

    const title = document.createElement("span");
    title.textContent = item.applicant_id || item.id;
    row.append(title);

    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Open";
    button.addEventListener("click", () => {
      openCase(item.id).catch(error => showMessage(error.message));
    });

    row.append(button);
    container.append(row);
  }

  if (!(data.items || []).length) {
    container.textContent = "No cases found.";
  }
}

async function openCase(caseId) {
  const data = await api(
    `/v1/workspace/cases/${encodeURIComponent(caseId)}`
  );

  element("case-detail").hidden = false;
  element("case-json").textContent =
    JSON.stringify(data, null, 2);
}

element("refresh-cases").addEventListener("click", async () => {
  try {
    await loadCases();
    showMessage("Case list refreshed");
  } catch (error) {
    showMessage(error.message);
  }
});

element("case-form").addEventListener("submit", async event => {
  event.preventDefault();

  const button = event.submitter;
  button.disabled = true;

  try {
    const profile = {
      applicant_id: element("applicant-id").value.trim(),
      consent_to_process: element("consent").checked
    };

    const created = await api("/v1/workspace/cases", {
      method: "POST",
      body: JSON.stringify({profile})
    });

    element("case-form").reset();

    await loadCases();
    await openCase(created.id);

    showMessage("Fictional case created successfully");
  } catch (error) {
    showMessage(error.message);
  } finally {
    button.disabled = false;
  }
});
