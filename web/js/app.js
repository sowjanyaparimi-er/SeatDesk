
const loginForm = document.getElementById("login-form");
const emailInput = document.getElementById("email");
const passwordInput = document.getElementById("password");

const registerForm = document.getElementById("register-form");
const registerFullNameInput = document.getElementById("register-full-name");
const registerEmailInput = document.getElementById("register-email");
const registerPasswordInput = document.getElementById("register-password");

const searchForm = document.getElementById("search-form");
const originInput = document.getElementById("origin");
const destinationInput = document.getElementById("destination");
const maxFareInput = document.getElementById("max-fare");

const message = document.getElementById("message");
const tripCount = document.getElementById("trip-count");
const tripList = document.getElementById("trip-list");

const authStatus = document.getElementById("auth-status");
const logoutButton = document.getElementById("logout-button");

function showMessage(text) {
  message.textContent = text;
}

function updateAuthStatus(user) {
  if (!user) {
    authStatus.textContent = "You are not logged in.";
    logoutButton.hidden = true;
    return;
  }

  authStatus.textContent =
    `Logged in as ${user.full_name} (${user.email})`;

  logoutButton.hidden = false;
  localStorage.setItem("seatdesk_full_name", user.full_name);
}

function restoreLoginStatus() {
  const token = localStorage.getItem("seatdesk_token");

  if (!token) {
    updateAuthStatus(null);
    return;
  }

  fetch(`${SeatDeskApi.API_BASE_URL}/auth/me`, {
    headers: {
      Authorization: `Bearer ${token}`,
    },
  })
    .then((res) => {
      if (res.status === 401) {
        if (localStorage.getItem("seatdesk_token") === token) {
          localStorage.removeItem("seatdesk_token");
          localStorage.removeItem("seatdesk_full_name");
          updateAuthStatus(null);
        }
        return null;
      }

      if (!res.ok) {
        throw new Error("Could not verify saved login");
      }

      return res.json();
    })
    .then((user) => {
      if (
        user &&
        localStorage.getItem("seatdesk_token") === token
      ) {
        updateAuthStatus(user);
      }
    })
    .catch(() => {
      if (localStorage.getItem("seatdesk_token") === token) {
        authStatus.textContent =
          "Unable to verify login. Check your connection.";
        logoutButton.hidden = false;
      }
    });
}

logoutButton.addEventListener("click", () => {
  localStorage.removeItem("seatdesk_token");
  localStorage.removeItem("seatdesk_full_name");

  loginForm.reset();
  registerForm.reset();

  updateAuthStatus(null);
  showMessage("You have logged out successfully.");
});

function showRegistrationPopup(user) {
  const overlay = document.createElement("div");
  overlay.className = "booking-overlay";

  const popup = document.createElement("div");
  popup.className = "booking-popup";

  const closeButton = document.createElement("button");
  closeButton.className = "popup-close";
  closeButton.type = "button";
  closeButton.textContent = "×";
  closeButton.setAttribute(
    "aria-label",
    "Close registration confirmation"
  );

  const closePopup = () => {
    overlay.remove();
    loginForm.closest(".panel").scrollIntoView({
      behavior: "smooth",
      block: "start",
    });
  };

  closeButton.addEventListener("click", closePopup);

  const icon = document.createElement("div");
  icon.className = "success-icon";
  icon.textContent = "✓";
  icon.setAttribute("aria-hidden", "true");

  const heading = document.createElement("h2");
  heading.textContent = "Registration Successful!";

  popup.append(closeButton, icon, heading);
  overlay.appendChild(popup);
  document.body.appendChild(overlay);

  overlay.addEventListener("click", (event) => {
    if (event.target === overlay) {
      closePopup();
    }
  });
}

function showLoginRequiredPopup() {
  const overlay = document.createElement("div");
  overlay.className = "booking-overlay";

  const popup = document.createElement("div");
  popup.className = "booking-popup";

  const closeButton = document.createElement("button");
  closeButton.className = "popup-close";
  closeButton.type = "button";
  closeButton.textContent = "×";
  closeButton.setAttribute("aria-label", "Close login reminder");
  closeButton.addEventListener("click", () => {
    overlay.remove();
  });

  const heading = document.createElement("h2");
  heading.textContent = "Login required";

  const message = document.createElement("p");
  message.textContent = "Please log in first to book a seat.";

  const loginButton = document.createElement("button");
  loginButton.type = "button";
  loginButton.textContent = "Go to Login";
  loginButton.addEventListener("click", () => {
    overlay.remove();
    loginForm.closest(".panel").scrollIntoView({
      behavior: "smooth",
      block: "start",
    });
  });

  popup.append(closeButton, heading, message, loginButton);
  overlay.appendChild(popup);
  document.body.appendChild(overlay);

  overlay.addEventListener("click", (event) => {
    if (event.target === overlay) {
      overlay.remove();
    }
  });
}

function showBookingPopup(booking) {
  const overlay = document.createElement("div");
  overlay.className = "booking-overlay";

  const popup = document.createElement("div");
  popup.className = "booking-popup";

  const closeButton = document.createElement("button");
  closeButton.className = "popup-close";
  closeButton.type = "button";
  closeButton.textContent = "×";
  closeButton.setAttribute(
    "aria-label",
    "Close booking confirmation"
  );

  closeButton.addEventListener("click", () => {
    overlay.remove();
  });

  const icon = document.createElement("div");
  icon.className = "success-icon";
  icon.textContent = "✓";

  const heading = document.createElement("h2");
  heading.textContent = "Your seat is reserved!";

  const description = document.createElement("p");
  description.textContent =
    "Your booking was created successfully.";

  const details = document.createElement("div");
  details.className = "booking-details";

  const passenger = document.createElement("p");
  passenger.textContent =
    `Passenger: ${localStorage.getItem("seatdesk_full_name") || ""}`;

  const bookingId = document.createElement("p");
  bookingId.textContent = `Booking ID: #${booking.id}`;

  const fare = document.createElement("p");
  fare.textContent = `Fare: INR ${booking.amount_inr}`;

  const status = document.createElement("p");
  status.textContent = "Status: Held";

  details.append(passenger, bookingId, fare, status);

  popup.append(
    closeButton,
    icon,
    heading,
    description,
    details
  );

  overlay.appendChild(popup);
  document.body.appendChild(overlay);

  overlay.addEventListener("click", (event) => {
    if (event.target === overlay) {
      overlay.remove();
    }
  });
}

function clearTripList() {
  tripList.textContent = "";
}

function currentFilters() {
  return {
    origin: originInput.value.trim(),
    destination: destinationInput.value.trim(),
    maxFare: maxFareInput.value.trim(),
  };
}

function appendParagraph(card, text) {
  const paragraph = document.createElement("p");
  paragraph.textContent = text;
  card.appendChild(paragraph);
}

function renderTrips(data) {
  clearTripList();

  tripCount.textContent = `Total matching trips: ${data.total}`;

  if (data.items.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "No trips found";
    tripList.appendChild(empty);
    return;
  }

  data.items.forEach((trip) => {
    const card = document.createElement("article");
    card.className = "trip-card";

    const heading = document.createElement("h3");
    heading.textContent =
      `${trip.origin} to ${trip.destination}`;

    card.appendChild(heading);

    appendParagraph(
      card,
      `${trip.operator} — ${trip.bus_type}`
    );

    appendParagraph(card, `Departure: ${trip.departure_at}`);
    appendParagraph(card, `Fare: INR ${trip.fare_inr}`);
    appendParagraph(card, `Seats left: ${trip.seats_left}`);

    const bookButton = document.createElement("button");
    bookButton.type = "button";
    bookButton.className = "book-btn";
    bookButton.dataset.tripId = trip.id;
    bookButton.textContent = "Book seat";

    card.appendChild(bookButton);
    tripList.appendChild(card);
  });
}

function loadTrips() {
  const filters = currentFilters();
  const fare = filters.maxFare;

  if (
    fare !== "" &&
    (
      !/^\d+$/.test(fare) ||
      !Number.isFinite(Number(fare)) ||
      Number(fare) <= 0
    )
  ) {
    showMessage("Max fare must be a positive whole number");
    return;
  }

  fetch(SeatDeskApi.buildTripsUrl(filters))
    .then((res) => {
      if (!res.ok) {
        throw new Error(`Request failed: ${res.status}`);
      }

      return res.json();
    })
    .then((data) => {
      if (
        !Array.isArray(data.items) ||
        typeof data.total !== "number"
      ) {
        throw new Error("Unexpected trips response format");
      }

      renderTrips(data);
    })
    .catch((error) => {
      console.error("Trip search failed:", error);
      showMessage(error.message);
    });
}

// LOGIN

loginForm.addEventListener("submit", (event) => {
  event.preventDefault();

  fetch(`${SeatDeskApi.API_BASE_URL}/auth/login`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      email: emailInput.value,
      password: passwordInput.value,
    }),
  })
    .then((res) =>
      res.json().then((data) => ({
        ok: res.ok,
        data,
      }))
    )
    .then(({ ok, data }) => {
      if (!ok) {
        showMessage(data.detail || "Login failed");
        return;
      }

      localStorage.setItem("seatdesk_token", data.access_token);
      localStorage.setItem(
        "seatdesk_full_name",
        data.user.full_name
      );

      updateAuthStatus(data.user);
      showMessage(`Logged in as ${data.user.email}`);
    })
    .catch(() => {
      showMessage("Could not reach SeatDesk");
    });
});

// REGISTRATION

registerForm.addEventListener("submit", (event) => {
  event.preventDefault();

  fetch(`${SeatDeskApi.API_BASE_URL}/auth/register`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      full_name: registerFullNameInput.value,
      email: registerEmailInput.value,
      password: registerPasswordInput.value,
    }),
  })
    .then((res) =>
      res.json().then((data) => ({
        status: res.status,
        data,
      }))
    )
    .then(({ status, data }) => {
      if (status !== 201) {
        showMessage(
          data.detail || `Registration failed: ${status}`
        );
        return;
      }

      showMessage("");
      showRegistrationPopup(data);
    })
    .catch(() => {
      showMessage("Could not reach SeatDesk");
    });
});

// TRIP SEARCH

searchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  loadTrips();
});

// BOOKING

tripList.addEventListener("click", (event) => {
  const bookButton = event.target.closest(".book-btn");

  if (!bookButton || !tripList.contains(bookButton)) {
    return;
  }

  const token = localStorage.getItem("seatdesk_token");

  if (!token) {
    showLoginRequiredPopup();
    return;
  }

  fetch(`${SeatDeskApi.API_BASE_URL}/bookings`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({
      trip_id: Number(bookButton.dataset.tripId),
      seats: 1,
    }),
  })
    .then((res) =>
      res.json().then((data) => ({
        status: res.status,
        data,
      }))
    )
    .then(({ status, data }) => {
      if (status === 200 || status === 201) {
        showMessage("");
        showBookingPopup(data);
        loadTrips();
        return;
      }

      if (typeof data.detail === "string") {
        showMessage(data.detail);
      }
    })
    .catch(() => {
      showMessage("Could not reach SeatDesk");
    });
});

// INITIAL PAGE LOAD

restoreLoginStatus();
loadTrips();
