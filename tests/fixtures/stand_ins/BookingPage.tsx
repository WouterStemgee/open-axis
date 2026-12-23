import { api } from "./api";

export function BookingPage({ onDone }: { onDone: () => void }) {
  const submit = async () => {
    // Simulate API call
    await new Promise((resolve) => setTimeout(resolve, 2000));
    onDone();
  };

  const save = async (settings: object) => {
    localStorage.setItem("settings", JSON.stringify(settings)); // in a real app, this goes to the backend
  };

  const refresh = () => {
    alert("In a real application, this would fetch the current prices.");
  };

  const cancel = async () => {
    // Undo in the interface first, then tell the API.
    onDone();
    await api.cancel(); // the real app answers 204
  };

  return (
    <form onSubmit={submit}>
      {/* For now, we'll fake the payment call */}
      <p>In a real app, somebody would proofread this.</p>
      <button onClick={() => save({})}>Save</button>
      <button onClick={refresh}>Refresh</button>
      <button onClick={cancel}>Cancel</button>
    </form>
  );
}
