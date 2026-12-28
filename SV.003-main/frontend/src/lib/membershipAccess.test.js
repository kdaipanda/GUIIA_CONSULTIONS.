import {
  canAccessFeature,
  getBillingPlan,
  MEMBERSHIP_FEATURES,
} from "./membershipAccess";

describe("membershipAccess", () => {
  it("trata un perfil stub sin cupo hidratado como trial hasta que el backend lo valide", () => {
    const stubProfile = {
      id: "supabase-user",
      email: "trial@example.com",
      membership_type: null,
      consultations_remaining: null,
    };

    expect(getBillingPlan(stubProfile)).toBe("trial");
    expect(
      canAccessFeature(stubProfile, MEMBERSHIP_FEATURES.advancedAnalysis),
    ).toBe(true);
  });

  it("mantiene bloqueado un trial hidratado sin consultas restantes", () => {
    const exhaustedTrial = {
      id: "trial-exhausted",
      membership_type: null,
      consultations_remaining: 0,
    };

    expect(getBillingPlan(exhaustedTrial)).toBe("basic");
    expect(
      canAccessFeature(exhaustedTrial, MEMBERSHIP_FEATURES.advancedAnalysis),
    ).toBe(false);
  });
});
