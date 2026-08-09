import { Search, MoreHorizontal, ChevronLeft, ChevronRight, QrCode, Download, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPremiumQr, exportUsersReport, getAllUsers, uploadPremiumPaymentImage, type PremiumQr } from "../../services/adminService";
import { getDatabase, ref, onValue } from "firebase/database";

const roleColors: Record<string, string> = {
  ADMIN: "bg-slate-800 text-white",
  USER: "bg-blue-100 text-blue-700",
};

const planColors: Record<string, string> = {
  PLUS: "bg-amber-100 text-amber-800 ring-1 ring-inset ring-amber-200",
  FREE: "bg-slate-100 text-slate-600 ring-1 ring-inset ring-slate-200",
};

export default function Users() {
  const [users, setUsers] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState("ALL");
  const [planFilter, setPlanFilter] = useState("ALL");
  const roleOptions = useMemo(
    () => [...new Set(users.map((user) => user.role?.name).filter(Boolean))].sort(),
    [users]
  );
  const planOptions = useMemo(
    () => [...new Set(users.map((user) => user.plan || "FREE"))].sort(),
    [users]
  );
  const filtered = users.filter((user) => {
    const query = search.trim().toLowerCase();
    const matchesSearch =
      !query ||
      (user.name || "").toLowerCase().includes(query) ||
      (user.email || "").toLowerCase().includes(query);
    const matchesRole = roleFilter === "ALL" || user.role?.name === roleFilter;
    const matchesPlan = planFilter === "ALL" || (user.plan || "FREE") === planFilter;

    return matchesSearch && matchesRole && matchesPlan;
  });
  const [presence, setPresence] = useState<any>({});
  const [premiumQr, setPremiumQr] = useState<PremiumQr | null>(null);
  const [creatingQr, setCreatingQr] = useState(false);
  const [exportingReport, setExportingReport] = useState(false);
  const [uploadingUserId, setUploadingUserId] = useState<string | null>(null);
  const [selectedUserId, setSelectedUserId] = useState<string | null>(null);
  const [openMenuUserId, setOpenMenuUserId] = useState<string | null>(null);
  const paymentImageInputRef = useRef<HTMLInputElement>(null);

  const choosePaymentImage = (firebaseUid: string) => {
    setOpenMenuUserId(null);
    setSelectedUserId(firebaseUid);
    paymentImageInputRef.current?.click();
  };

  const handlePaymentImageChange = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    const firebaseUid = selectedUserId;
    event.target.value = "";

    if (!file || !firebaseUid) return;
    if (!file.type.startsWith("image/")) {
      window.alert("Please select an image file.");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      window.alert("The image must not exceed 5 MB.");
      return;
    }

    setUploadingUserId(firebaseUid);
    try {
      await uploadPremiumPaymentImage(firebaseUid, file);
      window.location.reload();
    } catch (error) {
      window.alert(error instanceof Error ? error.message : "Could not upload payment image");
    } finally {
      setUploadingUserId(null);
      setSelectedUserId(null);
    }
  };

  const handleCreateQr = async () => {
    setCreatingQr(true);
    try {
      setPremiumQr(await createPremiumQr());
    } catch (error) {
      window.alert(error instanceof Error ? error.message : "Could not create QR code");
    } finally {
      setCreatingQr(false);
    }
  };

  const handleExportReport = async () => {
    setExportingReport(true);
    try {
      await exportUsersReport();
    } catch (error) {
      window.alert(error instanceof Error ? error.message : "Could not export users report");
    } finally {
      setExportingReport(false);
    }
  };

  useEffect(() => {
    const db = getDatabase();

    const presenceRef = ref(db, "presence");

    const unsubscribe = onValue(
      presenceRef,
      (snapshot) => {
        setPresence(snapshot.val() || {});
      }
    );

    return () => unsubscribe();
  }, []);

  useEffect(() => {
    const fetchUsers = async () => {
      try {
        const data = await getAllUsers();

        setUsers(data.filter((user: any) => user.status === true));
      } catch (error) {
        console.error(error);
      } finally {
        setLoading(false);
      }
    };

    fetchUsers();
  }, []);

  return (
    <div className="p-8 space-y-6">
      <input
        ref={paymentImageInputRef}
        type="file"
        accept="image/*"
        className="hidden"
        onChange={handlePaymentImageChange}
      />
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-800">Users</h1>
          <p className="text-sm text-slate-500 mt-0.5">Manage and monitor all registered users.</p>
        </div>
        <div className="flex items-center gap-2">
          <button disabled={exportingReport} onClick={handleExportReport} className="flex items-center gap-2 border border-slate-200 bg-white text-slate-700 px-4 py-2 rounded-xl text-sm font-semibold hover:bg-slate-50 disabled:opacity-60 transition-colors shadow-sm">
            <Download size={15} />
            {exportingReport ? "Exporting..." : "Export report"}
          </button>
          <button disabled={creatingQr} onClick={handleCreateQr} className="flex items-center gap-2 bg-slate-800 text-white px-4 py-2 rounded-xl text-sm font-semibold hover:bg-slate-700 disabled:opacity-60 transition-colors shadow-sm">
            <QrCode size={15} />
            {creatingQr ? "Creating..." : "Create 7-day Premium QR"}
          </button>
        </div>
      </div>

      {premiumQr && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4" onClick={() => setPremiumQr(null)}>
          <div className="relative w-full max-w-sm rounded-2xl bg-white p-6 text-center shadow-xl" onClick={(event) => event.stopPropagation()}>
            <button aria-label="Close" onClick={() => setPremiumQr(null)} className="absolute right-4 top-4 text-slate-400 hover:text-slate-700"><X size={20} /></button>
            <h2 className="text-xl font-bold text-slate-800">7-day Premium QR</h2>
            <p className="mt-1 text-sm text-slate-500">One use only · expires {new Date(premiumQr.expiresAt).toLocaleString()}</p>
            <img className="mx-auto my-5 w-64 rounded-xl border border-slate-100" src={premiumQr.qrCodeDataUrl} alt="One-time Premium QR code" />
            <a href={premiumQr.qrCodeDataUrl} download="wego-premium-7-days.png" className="flex items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700">
              <Download size={16} /> Download QR
            </a>
          </div>
        </div>
      )}

      {/* Search & filter */}
      <div className="bg-white rounded-2xl border border-slate-100 shadow-sm overflow-hidden">
        <div className="p-4 border-b border-slate-100 flex items-center gap-3">
          <div className="relative flex-1 max-w-xs">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search users..."
              className="w-full pl-8 pr-4 py-1.5 text-sm bg-slate-50 border border-slate-200 rounded-lg text-slate-600 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-slate-200 transition-all"
            />
          </div>
          <span className="text-xs text-slate-400 ml-auto">{filtered.length} users found</span>
        </div>

        {/* Table */}
        <table className="w-full">
          <thead>
            <tr className="bg-slate-50">
              <th className="text-left px-5 py-3 text-[10px] font-semibold text-slate-400 uppercase tracking-wider">Name</th>
              <th className="text-left px-5 py-2 text-[10px] font-semibold text-slate-400 uppercase tracking-wider">
                <label className="flex flex-col gap-1">
                  <span>Role</span>
                  <select
                    aria-label="Filter users by role"
                    value={roleFilter}
                    onChange={(event) => setRoleFilter(event.target.value)}
                    className="w-24 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium normal-case tracking-normal text-slate-600 outline-none focus:ring-2 focus:ring-slate-200"
                  >
                    <option value="ALL">All roles</option>
                    {roleOptions.map((role) => <option key={role} value={role}>{role}</option>)}
                  </select>
                </label>
              </th>
              <th className="text-left px-5 py-2 text-[10px] font-semibold text-slate-400 uppercase tracking-wider">
                <label className="flex flex-col gap-1">
                  <span>Plan</span>
                  <select
                    aria-label="Filter users by plan"
                    value={planFilter}
                    onChange={(event) => setPlanFilter(event.target.value)}
                    className="w-24 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium normal-case tracking-normal text-slate-600 outline-none focus:ring-2 focus:ring-slate-200"
                  >
                    <option value="ALL">All plans</option>
                    {planOptions.map((plan) => <option key={plan} value={plan}>{plan}</option>)}
                  </select>
                </label>
              </th>
              {["Status", "Joined", "Premium Payment", ""].map((heading) => (
                <th key={heading} className="text-left px-5 py-3 text-[10px] font-semibold text-slate-400 uppercase tracking-wider">
                  {heading}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-50">
            {filtered.map((user) => {
              const online =
                presence[user.firebaseUid]?.online;

              return (
                <tr key={user.firebaseUid} className="hover:bg-slate-50/60 transition-colors group">
                  <td className="px-5 py-3.5">
                    <div className="flex items-center gap-3">
                      <div className="w-8 h-8 rounded-full bg-slate-700 flex items-center justify-center shrink-0">
                        <span className="text-white text-xs font-bold">
                          {user.name.split(" ").map((n) => n[0]).join("").slice(0, 2)}
                        </span>
                      </div>
                      <div>
                        <p className="text-sm font-medium text-slate-800">{user.name}</p>
                        <p className="text-xs text-slate-400">{user.email}</p>
                      </div>
                    </div>
                  </td>
                  <td className="px-5 py-3.5">
                    <span className={`text-[10px] font-semibold px-2.5 py-1 rounded-full ${roleColors[user.role?.name]}`}>
                      {user.role?.name}
                    </span>
                  </td>
                  <td className="px-5 py-3.5">
                    <span className={`inline-flex rounded-full px-2.5 py-1 text-[10px] font-semibold ${planColors[user.plan || "FREE"] || planColors.FREE}`}>
                      {user.plan || "FREE"}
                    </span>
                  </td>
                  <td className="px-5 py-3.5">
                    <span
                      className={`flex items-center gap-1.5 text-xs font-medium ${online
                          ? "text-emerald-600"
                          : "text-slate-400"
                        }`}
                    >
                      <span
                        className={`w-1.5 h-1.5 rounded-full ${online
                            ? "bg-emerald-400"
                            : "bg-slate-300"
                          }`}
                      />
                      {online ? "Online" : "Offline"}
                    </span>
                  </td>
                  <td className="px-5 py-3.5 text-xs text-slate-500">{new Date(user.createdAt).toLocaleDateString()}</td>
                  <td className="px-5 py-3.5">
                    {user.premiumPaymentImageUrl ? (
                      <a
                        href={user.premiumPaymentImageUrl}
                        target="_blank"
                        rel="noreferrer"
                        title="View full payment image"
                      >
                        <img
                          src={user.premiumPaymentImageUrl}
                          alt={`Premium payment by ${user.name}`}
                          className="h-10 w-10 rounded-lg border border-slate-200 object-cover hover:opacity-80"
                        />
                      </a>
                    ) : (
                      <span className="text-xs text-slate-400">No image</span>
                    )}
                  </td>
                  <td className="relative px-5 py-3.5 text-right">
                    <button
                      type="button"
                      disabled={uploadingUserId === user.firebaseUid}
                      onClick={() => setOpenMenuUserId((current) =>
                        current === user.firebaseUid ? null : user.firebaseUid
                      )}
                      title="User actions"
                      aria-haspopup="menu"
                      aria-expanded={openMenuUserId === user.firebaseUid}
                      className={`p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 disabled:opacity-50 transition-all ${
                        openMenuUserId === user.firebaseUid
                          ? "bg-slate-100 text-slate-700 opacity-100"
                          : "opacity-0 group-hover:opacity-100"
                      }`}
                    >
                      <MoreHorizontal size={15} />
                    </button>
                    {openMenuUserId === user.firebaseUid && (
                      <div
                        role="menu"
                        className="absolute right-5 top-11 z-20 min-w-36 rounded-lg border border-slate-200 bg-white p-1 shadow-lg"
                      >
                        <button
                          type="button"
                          role="menuitem"
                          onClick={() => choosePaymentImage(user.firebaseUid)}
                          className="w-full rounded-md px-3 py-2 text-left text-xs font-medium text-slate-700 hover:bg-slate-100"
                        >
                          Upload image
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>

        {/* Pagination */}
        <div className="px-5 py-3 border-t border-slate-100 flex items-center justify-between">
          <p className="text-xs text-slate-400">Showing {filtered.length} of {users.length} users</p>
          <div className="flex gap-1">
            <button className="p-1.5 rounded-lg border border-slate-200 text-slate-400 hover:text-slate-700 hover:bg-slate-50 transition-colors">
              <ChevronLeft size={14} />
            </button>
            <button className="w-7 h-7 rounded-lg bg-slate-800 text-white text-xs font-semibold">1</button>
            <button className="w-7 h-7 rounded-lg text-slate-500 text-xs hover:bg-slate-100 transition-colors">2</button>
            <button className="p-1.5 rounded-lg border border-slate-200 text-slate-400 hover:text-slate-700 hover:bg-slate-50 transition-colors">
              <ChevronRight size={14} />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
