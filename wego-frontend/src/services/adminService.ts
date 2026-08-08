import { getAuth, signOut } from "firebase/auth";

const API_URL = import.meta.env.VITE_API_URL;

async function getAuthHeader() {
    const auth = getAuth();
    await auth.authStateReady();
    const user = auth.currentUser;

    if (!user) {
        throw new Error("User not authenticated");
    }

    const token = await user.getIdToken();

    return {
        Authorization: `Bearer ${token}`,
    };
}


export const getUserCount = async () => {
    const headers = await getAuthHeader();

    const res = await fetch(
        `${API_URL}/api/admin/users/count`,
        {
            headers,
        }
    );

    if (!res.ok) {
        throw new Error("Failed to fetch user count");
    }

    return res.json();
};

export async function getAllUsers() {
    const headers = await getAuthHeader();

    const res = await fetch(`${API_URL}/api/admin/users`, {
        headers,
    });

    if (!res.ok) {
        throw new Error("Failed to fetch users");
    }

    return res.json();
}

export async function uploadPremiumPaymentImage(firebaseUid: string, image: File) {
    const headers = await getAuthHeader();
    const formData = new FormData();
    formData.append("image", image);

    const res = await fetch(
        `${API_URL}/api/admin/users/${encodeURIComponent(firebaseUid)}/premium-payment-image`,
        {
            method: "PUT",
            headers,
            body: formData,
        }
    );

    if (!res.ok) {
        throw new Error((await res.text()) || "Failed to upload payment image");
    }

    return res.json() as Promise<{ premiumPaymentImageUrl: string }>;
}

export type PremiumQr = {
    redeemUrl: string;
    qrCodeDataUrl: string;
    expiresAt: string;
    premiumDays: number;
};

export async function createPremiumQr(): Promise<PremiumQr> {
    const headers = await getAuthHeader();
    const res = await fetch(`${API_URL}/api/admin/premium-qr`, {
        method: "POST",
        headers,
    });
    if (!res.ok) throw new Error((await res.text()) || "Failed to create Premium QR");
    return res.json();
}

const csvCell = (value: unknown) => {
    let text = value == null ? "" : String(value);
    if (/^[=+\-@]/.test(text)) text = `'${text}`;
    return `"${text.replace(/"/g, '""')}"`;
};

export async function exportUsersReport() {
    const users = await getAllUsers();
    const columns = [
        ["Firebase UID", (user: any) => user.firebaseUid],
        ["Name", (user: any) => user.name],
        ["Email", (user: any) => user.email],
        ["Role", (user: any) => user.role?.name],
        ["Plan", (user: any) => user.plan || "FREE"],
        ["Plan expires at", (user: any) => user.planExpiresAt],
        ["Status", (user: any) => user.status === true ? "ACTIVE" : "INACTIVE"],
        ["Joined at", (user: any) => user.createdAt],
        ["Premium payment image", (user: any) => user.premiumPaymentImageUrl],
    ] as const;

    const rows = [
        columns.map(([heading]) => csvCell(heading)).join(","),
        ...users.map((user: any) =>
            columns.map(([, getValue]) => csvCell(getValue(user))).join(",")
        ),
    ];
    const blob = new Blob(["\uFEFF", rows.join("\r\n")], {
        type: "text/csv;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `wego-users-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
}

export const getScheduleCount = async () => {
    const headers = await getAuthHeader();

    const res = await fetch(
        `${API_URL}/api/admin/schedules/count`,
        {
            headers,
        }
    );

    if (!res.ok) {
        throw new Error("Failed to fetch schedule count");
    }

    return res.json();
};

export const getAllSchedules = async () => {
    const headers = await getAuthHeader();

    const res = await fetch(
        `${API_URL}/api/admin/schedules`,
        {
            headers,
        }
    );

    if (!res.ok) {
        throw new Error("Failed to fetch schedules");
    }

    return res.json();
};

export const getQueryCount = async () => {
    const headers = await getAuthHeader();

    const res = await fetch(
        `${API_URL}/api/admin/queries/count`,
        {
            headers,
        }
    );

    if (!res.ok) {
        throw new Error("Failed to fetch query count");
    }

    return res.json();
};

export const getAllQueries = async () => {
    const headers = await getAuthHeader();

    const res = await fetch(
        `${API_URL}/api/admin/queries`,
        {
            headers,
        }
    );

    if (!res.ok) {
        throw new Error("Failed to fetch queries");
    }

    return res.json();
};

export const getInteractionHeatmap = async () => {
    const headers = await getAuthHeader();

    const res = await fetch(
        `${API_URL}/api/admin/queries/heatmap`,
        {
            headers,
        }
    );

    return res.json();
};

export const logout = async () => {
    const headers = await getAuthHeader();

    const res = await fetch(`${API_URL}/api/auth/logout`, {
        method: "POST",
        headers,
    });

    if (!res.ok) {
        throw new Error("Logout failed");
    }

    // logout phía client
    await signOut(getAuth());

    return res.text();
};

export const getRecentActivities = async () => {
    const headers = await getAuthHeader();

    const res = await fetch(
        `${API_URL}/api/admin/activities`,
        {
            headers,
        }
    );

    if (!res.ok) {
        const detail = await res.text();
        throw new Error(
            `Failed to fetch activities (${res.status})${detail ? `: ${detail}` : ""}`
        );
    }

    return res.json();
};

export const getScheduleTrend = async () => {
    const headers = await getAuthHeader();

    const res = await fetch(
        `${API_URL}/api/admin/schedules/trend`,
        {
            headers,
        }
    );

    if (!res.ok) {
        throw new Error("Failed to fetch trend");
    }

    return res.json();
};

export const getAvgResponseTime =
    async () => {

        const headers =
            await getAuthHeader();

        const res = await fetch(
            `${API_URL}/api/admin/queries/avg-response-time`,
            {
                headers,
            }
        );

        return res.json();
    };

export const getAvgTimeToFirstSchedule =
    async () => {

        const headers =
            await getAuthHeader();

        const res = await fetch(
            `${API_URL}/api/admin/schedules/avg-time-to-first`,
            {
                headers,
            }
        );

        if (!res.ok) {
            throw new Error(
                "Failed to fetch avg time"
            );
        }

        return res.json();
    };
