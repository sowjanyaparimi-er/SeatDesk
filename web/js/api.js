const API_BASE_URL = "http://127.0.0.1:8000";

function buildTripsUrl(filters) {
  const parameters = [];

  if (filters.origin !== "") {
    parameters.push(`origin=${encodeURIComponent(filters.origin)}`);
  }
  if (filters.destination !== "") {
    parameters.push(
      `destination=${encodeURIComponent(filters.destination)}`,
    );
  }
  if (filters.maxFare !== "") {
    parameters.push(`max_fare=${encodeURIComponent(filters.maxFare)}`);
  }

  const query = parameters.length > 0 ? `?${parameters.join("&")}` : "";
  return `${API_BASE_URL}/trips${query}`;
}

window.SeatDeskApi = {
  API_BASE_URL,
  buildTripsUrl,
};
