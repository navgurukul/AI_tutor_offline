"""Chapters 5, 6, 7, and 8 questions for the NCERT Class 12 Physics Golden Dataset."""

def get_part2_questions() -> list[dict]:
    questions = []
    
    # -------------------------------------------------------------
    # Chapter 5: Magnetism and Matter (Q077 - Q094) - 18 questions
    # -------------------------------------------------------------
    ch5 = [
        {
            "question_id": "Q077",
            "question": "State Gauss's Law in magnetism and explain its physical significance.",
            "expected_answer": "Gauss's Law for magnetism states that the net magnetic flux through any closed Gaussian surface is always zero: closed_integral(B . dS) = 0. Its physical significance is that isolated magnetic poles (magnetic monopoles) do not exist in nature; magnetic poles always exist in equal and opposite pairs (dipoles).",
            "relevant_chunks": [
                "Gauss's law for magnetism: The net magnetic flux through any closed surface is always zero: oint B . dS = 0.",
                "This implies that isolated magnetic monopoles do not exist. Magnetic lines of force form continuous closed loops."
            ],
            "judging_criteria": [
                "States closed surface magnetic flux is zero (oint B . dS = 0)",
                "Explains non-existence of magnetic monopoles",
                "Mentions magnetic field lines form continuous closed loops"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 156}
        },
        {
            "question_id": "Q078",
            "question": "Compare electric dipole field lines with magnetic field lines of a bar magnet.",
            "expected_answer": "Electric dipole field lines originate on positive charges and terminate on negative charges; they do not form closed loops because the electrostatic field is conservative. In contrast, magnetic field lines are continuous closed loops; outside the magnet they run from North to South pole, and inside the magnet they run from South to North pole, reflecting the absence of isolated magnetic charges.",
            "relevant_chunks": [
                "The magnetic field lines of a magnet form continuous closed loops. This is unlike the electric dipole lines which begin from a positive charge and end on a negative charge.",
                "Outside the bar magnet, lines run from north to south, and inside from south to north."
            ],
            "judging_criteria": [
                "Contrasts open electric lines with closed continuous magnetic loops",
                "Specifies outside magnet direction: N to S",
                "Specifies inside magnet direction: S to N"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 154}
        },
        {
            "question_id": "Q079",
            "question": "What is the magnetic field on the axial line and equatorial line of a short bar magnet?",
            "expected_answer": "For a short bar magnet of magnetic dipole moment m at distance r (r >> length): on the axial line, B_axial = (mu_0 / 4*pi) * (2*m / r^3) along the direction of m; on the equatorial line, B_equatorial = (mu_0 / 4*pi) * (m / r^3) opposite to the direction of m. Thus, B_axial = 2 * B_equatorial at the same distance.",
            "relevant_chunks": [
                "Axial field of a short bar magnet: B_axial = (mu_0 / (4 * pi)) * (2 * m / r^3).",
                "Equatorial field: B_equatorial = (mu_0 / (4 * pi)) * (m / r^3). Thus, B_axial = 2 * B_equatorial."
            ],
            "judging_criteria": [
                "Provides axial formula with 2m/r^3",
                "Provides equatorial formula with m/r^3",
                "Notes B_axial = 2 * B_equatorial and 1/r^3 dependence"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 155}
        },
        {
            "question_id": "Q080",
            "question": "Define the magnetic elements of the Earth.",
            "expected_answer": "The magnetic elements of the Earth that completely describe the terrestrial magnetic field at a place are: (1) Magnetic Declination (D): the angle between true geographic north and magnetic north. (2) Magnetic Dip or Inclination (I): the angle that the total magnetic field of the Earth makes with the horizontal in the magnetic meridian. (3) Horizontal Component (B_H): the component of the Earth's total magnetic field in the horizontal direction, B_H = B * cos(I).",
            "relevant_chunks": [
                "The Earth's magnetic elements are magnetic declination, magnetic inclination or dip, and the horizontal component of Earth's magnetic field B_H = B cos(I)."
            ],
            "judging_criteria": [
                "Defines Magnetic Declination (angle between geographic and magnetic meridian)",
                "Defines Magnetic Dip (angle between total field and horizontal)",
                "Defines Horizontal Component B_H = B cos(I)"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 159}
        },
        {
            "question_id": "Q081",
            "question": "What is the value of the angle of dip at the Earth's magnetic poles and at the magnetic equator?",
            "expected_answer": "At the Earth's magnetic poles, the magnetic field is completely vertical, so the angle of dip is I = 90 degrees. At the magnetic equator, the magnetic field is purely horizontal, so the angle of dip is I = 0 degrees.",
            "relevant_chunks": [
                "At the magnetic poles, the magnetic field is directed vertically into the earth, so the angle of dip is 90 degrees.",
                "At the magnetic equator, the dip angle is zero degrees as the magnetic needle aligns horizontally."
            ],
            "judging_criteria": [
                "States dip angle is 90 degrees at magnetic poles",
                "States dip angle is 0 degrees at magnetic equator",
                "Explains vertical vs horizontal alignment"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 160}
        },
        {
            "question_id": "Q082",
            "question": "Define Magnetization (M) and Magnetic Intensity (H), and state their SI units.",
            "expected_answer": "Magnetization M is defined as the net magnetic dipole moment per unit volume of a magnetized material: M = m_net / V. Its SI unit is Ampere per meter (A m^-1). Magnetic Intensity H represents the external magnetizing field capability, defined by B = mu_0 * (H + M) or H = B/mu_0 - M, with the same SI unit, Ampere per meter (A m^-1).",
            "relevant_chunks": [
                "Magnetisation M is defined as the net magnetic moment per unit volume: M = m_net / V. Its unit is A m^-1.",
                "The magnetic intensity H is defined by B = mu_0 * (H + M). Its unit is also A m^-1."
            ],
            "judging_criteria": [
                "Defines M = net magnetic moment / volume",
                "Defines H through relation B = mu_0 (H + M)",
                "States SI unit A m^-1 for both"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 161}
        },
        {
            "question_id": "Q083",
            "question": "Define magnetic susceptibility (chi_m) and relative magnetic permeability (mu_r).",
            "expected_answer": "Magnetic susceptibility (chi_m) is a dimensionless measure of how easily a material becomes magnetized in an applied field, given by M = chi_m * H. Relative magnetic permeability (mu_r) is the ratio of permeability of the medium to free space, given by mu_r = 1 + chi_m = mu / mu_0.",
            "relevant_chunks": [
                "Magnetic susceptibility chi is defined by M = chi * H. It is a dimensionless constant.",
                "Relative permeability mu_r is related to susceptibility by mu_r = 1 + chi."
            ],
            "judging_criteria": [
                "Defines susceptibility chi_m = M / H",
                "States dimensionless relationship mu_r = 1 + chi_m",
                "Relates mu_r = mu / mu_0"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 162}
        },
        {
            "question_id": "Q084",
            "question": "Distinguish between diamagnetic, paramagnetic, and ferromagnetic materials based on magnetic susceptibility.",
            "expected_answer": "(1) Diamagnetic materials have small and negative susceptibility (-1 <= chi_m < 0), slightly repelled by magnetic fields. (2) Paramagnetic materials have small and positive susceptibility (0 < chi_m < epsilon), weakly attracted by magnetic fields. (3) Ferromagnetic materials have very large and positive susceptibility (chi_m >> 1000), strongly attracted by magnetic fields and retaining magnetization.",
            "relevant_chunks": [
                "Diamagnetic substances have small, negative susceptibility (-1 <= chi < 0) and are weakly repelled by magnets.",
                "Paramagnetic substances have small, positive susceptibility (0 < chi < 10^-3) and are weakly attracted.",
                "Ferromagnetic substances have very large positive susceptibility (chi >> 1000) and are strongly magnetized in the direction of the field."
            ],
            "judging_criteria": [
                "States diamagnetic has small, negative chi_m",
                "States paramagnetic has small, positive chi_m",
                "States ferromagnetic has very large, positive chi_m"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 164}
        },
        {
            "question_id": "Q085",
            "question": "State Curie's Law in magnetism.",
            "expected_answer": "Curie's Law states that for paramagnetic materials, the magnetization M is directly proportional to the applied magnetic field B_0 and inversely proportional to the absolute temperature T: M = C * (B_0 / T), or magnetic susceptibility chi_m = C * mu_0 / T = C' / T, where C is Curie's constant.",
            "relevant_chunks": [
                "Curie's law for paramagnets states that susceptibility is inversely proportional to absolute temperature: chi = C * mu_0 / T, where C is Curie's constant."
            ],
            "judging_criteria": [
                "States chi is inversely proportional to absolute temperature T",
                "Provides formula chi = C / T",
                "Identifies C as Curie's constant and specifies paramagnets"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 165}
        },
        {
            "question_id": "Q086",
            "question": "What is Curie temperature (T_c) of a ferromagnetic material?",
            "expected_answer": "The Curie temperature (T_c) is the critical temperature above which a ferromagnetic material loses its spontaneous magnetization and transitions into a paramagnetic material. Above T_c, susceptibility follows the Curie-Weiss Law: chi_m = C / (T - T_c) for T > T_c.",
            "relevant_chunks": [
                "The temperature of transition from ferromagnetism to paramagnetism is called the Curie temperature T_c.",
                "Above T_c, the susceptibility varies as chi = C / (T - T_c) (Curie-Weiss law)."
            ],
            "judging_criteria": [
                "Defines T_c as transition temperature from ferromagnetic to paramagnetic",
                "States thermal agitation destroys domain alignment",
                "Provides Curie-Weiss law chi = C / (T - T_c)"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 166}
        },
        {
            "question_id": "Q087",
            "question": "Why is diamagnetism universal and temperature-independent?",
            "expected_answer": "Diamagnetism arises from the orbital motion of electrons in all atoms. When an external magnetic field is applied, Lenz's law dictates that induced orbital magnetic moments oppose the external field, which occurs in every material. Because this induced opposing moment depends only on atomic structure and electron orbits rather than thermal orientation of permanent dipoles, diamagnetism is temperature-independent.",
            "relevant_chunks": [
                "Diamagnetism is present in all materials. The induced dipole moments oppose the applied field in accordance with Lenz's law.",
                "Unlike paramagnetism, diamagnetism is independent of temperature."
            ],
            "judging_criteria": [
                "Explains orbital electron response opposing field via Lenz's law",
                "Explains why it exists in all substances",
                "Highlights temperature-independence"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 165}
        },
        {
            "question_id": "Q088",
            "question": "What is magnetic retentivity and coercivity in a hysteresis loop?",
            "expected_answer": "In a magnetic hysteresis loop (B-H curve): (1) Retentivity (or remanence) is the value of residual magnetic flux density B remaining in the ferromagnetic material when the magnetizing field H is reduced to zero. (2) Coercivity is the magnitude of the reverse magnetizing field H required to completely demagnetize the material (reduce B back to zero).",
            "relevant_chunks": [
                "Retentivity is the value of B remaining in the specimen when the magnetising field H is reduced to zero.",
                "Coercivity is the value of the reverse field H required to reduce the residual magnetization B to zero."
            ],
            "judging_criteria": [
                "Defines retentivity as residual B when H = 0",
                "Defines coercivity as reverse H needed to make B = 0",
                "Relates both to the hysteresis loop of ferromagnets"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 167}
        },
        {
            "question_id": "Q089",
            "question": "Compare the magnetic properties required for making permanent magnets versus electromagnet cores.",
            "expected_answer": "Permanent magnets require material with high retentivity (so they retain strong magnetization) and high coercivity (so they resist demagnetization by stray fields), with large hysteresis loop area (e.g., Alnico, steel). Electromagnet cores and transformer cores require high permeability, high retentivity, but low coercivity and narrow hysteresis loop area to minimize energy dissipation during rapid AC magnetization cycles (e.g., Soft Iron).",
            "relevant_chunks": [
                "Permanent magnets should have high retentivity and high coercivity so that magnetization is not easily erased (e.g., Alnico).",
                "Electromagnets and transformer cores should have high permeability and low coercivity (narrow hysteresis loop) to minimize heating losses (e.g., soft iron)."
            ],
            "judging_criteria": [
                "Specifies high retentivity and high coercivity for permanent magnets",
                "Specifies high permeability and low coercivity for electromagnets",
                "Contrasts wide vs narrow hysteresis loops and energy losses"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 168}
        },
        {
            "question_id": "Q090",
            "question": "What is the Meissner effect in superconductors?",
            "expected_answer": "The Meissner effect is the phenomenon in which a superconducting material cooled below its critical transition temperature completely expels all magnetic flux from its interior, producing B = 0 inside. Consequently, a superconductor exhibits perfect diamagnetism with magnetic susceptibility chi_m = -1 and relative permeability mu_r = 0.",
            "relevant_chunks": [
                "The phenomenon of perfect diamagnetism in superconductors is called the Meissner effect: B = 0 inside the superconductor.",
                "For a superconductor, susceptibility is chi = -1 and relative permeability is mu_r = 0."
            ],
            "judging_criteria": [
                "States total expulsion of magnetic flux (B = 0 inside)",
                "Defines as perfect diamagnetism",
                "States values chi_m = -1 and mu_r = 0"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 165}
        },
        {
            "question_id": "Q091",
            "question": "What is the potential energy of a magnetic dipole in a uniform magnetic field?",
            "expected_answer": "The potential energy of a magnetic dipole with dipole moment m in a uniform magnetic field B is U = -m . B = -m * B * cos(theta), where theta is the angle between m and B. The dipole is in stable equilibrium when aligned with the field (theta = 0 deg, U = -mB) and unstable equilibrium when anti-aligned (theta = 180 deg, U = +mB).",
            "relevant_chunks": [
                "The magnetic potential energy of a dipole is U = -m . B = -m B cos(theta).",
                "The energy is minimum (-mB) when m is parallel to B (stable equilibrium) and maximum (+mB) when m is antiparallel to B (unstable equilibrium)."
            ],
            "judging_criteria": [
                "States formula U = -m . B = -m B cos(theta)",
                "Identifies stable equilibrium at theta = 0 deg",
                "Identifies unstable equilibrium at theta = 180 deg"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 158}
        },
        {
            "question_id": "Q092",
            "question": "What are ferromagnetic domains?",
            "expected_answer": "In ferromagnetic materials, exchange coupling causes microscopic regions (of size ~1 mm containing 10^11 to 10^14 atoms) to have all atomic magnetic dipoles aligned spontaneously in the same direction. These regions are called magnetic domains. In an unmagnetized ferromagnet, the domain magnetic moments are randomly oriented, resulting in zero net magnetization.",
            "relevant_chunks": [
                "In a ferromagnetic material, atomic dipole moments are spontaneously aligned in regions called domains.",
                "In an unmagnetized sample, the directions of magnetization of different domains are randomly oriented, so the net magnetic moment is zero."
            ],
            "judging_criteria": [
                "Defines domains as microscopic regions of aligned atomic dipoles",
                "Explains exchange interaction alignment",
                "Explains random domain orientation leads to zero net magnetization"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 166}
        },
        {
            "question_id": "Q093",
            "question": "Write the relationship between the horizontal component B_H, vertical component B_V, and angle of dip I of Earth's magnetic field.",
            "expected_answer": "The Earth's total magnetic field B resolves into horizontal and vertical components: B_H = B * cos(I) and B_V = B * sin(I). Dividing the two gives tan(I) = B_V / B_H, and the total magnetic field magnitude is B = sqrt(B_H^2 + B_V^2).",
            "relevant_chunks": [
                "Horizontal component B_H = B cos(I) and vertical component B_V = B sin(I).",
                "Therefore, tan(I) = B_V / B_H and B = sqrt(B_H^2 + B_V^2)."
            ],
            "judging_criteria": [
                "Provides B_H = B cos(I) and B_V = B sin(I)",
                "Provides relation tan(I) = B_V / B_H",
                "Shows B = sqrt(B_H^2 + B_V^2)"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 160}
        },
        {
            "question_id": "Q094",
            "question": "Why does a freely suspended magnetic needle point approximately North-South?",
            "expected_answer": "A freely suspended magnetic needle aligns itself along the magnetic meridian because the Earth behaves like a giant magnetic dipole. The Earth's magnetic south pole is located near the geographic north pole, and the Earth's magnetic north pole is located near the geographic south pole. The north-seeking pole of the compass needle is attracted towards the Earth's magnetic south (geographic north).",
            "relevant_chunks": [
                "The earth behaves as a magnetic dipole with its magnetic south pole situated near the geographic north pole and magnetic north pole near geographic south pole.",
                "A freely suspended magnetic needle therefore points approximately towards geographic north-south direction."
            ],
            "judging_criteria": [
                "Explains Earth's behavior as a magnetic dipole",
                "Notes Earth's magnetic south is near geographic north",
                "Explains attraction of north-seeking pole to Earth's magnetic south"
            ],
            "source": {"chapter": "MAGNETISM AND MATTER", "page": 159}
        }
    ]
    questions.extend(ch5)
    
    # -------------------------------------------------------------
    # Chapter 6: Electromagnetic Induction (Q095 - Q113) - 19 questions
    # -------------------------------------------------------------
    ch6 = [
        {
            "question_id": "Q095",
            "question": "State Faraday's Law of Electromagnetic Induction.",
            "expected_answer": "Faraday's Law of Electromagnetic Induction states that whenever the magnetic flux linked with a closed electrical circuit changes with time, an electromotive force (EMF) is induced in the circuit. The magnitude of the induced EMF is directly proportional to the time rate of change of magnetic flux: epsilon = -dPhi_B / dt (for N turns, epsilon = -N * dPhi_B / dt).",
            "relevant_chunks": [
                "Faraday's law of induction states that the magnitude of the induced emf in a circuit is equal to the time rate of change of magnetic flux through the circuit: epsilon = -dPhi_B / dt.",
                "For a coil of N turns, epsilon = -N * dPhi_B / dt."
            ],
            "judging_criteria": [
                "States induced EMF equals rate of change of magnetic flux",
                "Provides formula epsilon = -dPhi_B / dt",
                "Includes turn factor N for coil: epsilon = -N dPhi_B / dt"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 174}
        },
        {
            "question_id": "Q096",
            "question": "State Lenz's Law and explain how it illustrates conservation of energy.",
            "expected_answer": "Lenz's Law states that the polarity of an induced EMF is always such that it tends to produce an electric current whose magnetic field opposes the change in magnetic flux that produced it (indicated by the negative sign in epsilon = -dPhi/dt). It reflects conservation of energy: mechanical work done against this opposing magnetic force is converted into electrical energy of the induced current.",
            "relevant_chunks": [
                "Lenz's law states that the polarity of induced emf is such that it tends to produce a current which opposes the change in magnetic flux that produces it.",
                "Lenz's law is a consequence of the law of conservation of energy: the mechanical work done against the opposing force is converted into electrical energy."
            ],
            "judging_criteria": [
                "Defines Lenz's law (induced current opposes cause/change in flux)",
                "Links negative sign in Faraday's law to Lenz's law",
                "Explains mechanical work done against opposition converts to electrical energy"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 176}
        },
        {
            "question_id": "Q097",
            "question": "Define magnetic flux and state its SI unit and dimensional formula.",
            "expected_answer": "Magnetic flux (Phi_B) through a planar surface of area A in a uniform magnetic field B is defined as Phi_B = B . A = B * A * cos(theta), where theta is the angle between B and the normal to area A. Its SI unit is the Weber (Wb) or Tesla meter squared (T m^2). Its dimensional formula is [M L^2 T^-2 A^-1].",
            "relevant_chunks": [
                "Magnetic flux through a plane of area A in a uniform magnetic field B is Phi_B = B . A = B A cos(theta).",
                "The SI unit of magnetic flux is weber (Wb) or tesla metre^2 (T m^2). Dimension is [M L^2 T^-2 A^-1]."
            ],
            "judging_criteria": [
                "Defines Phi_B = B . A = B A cos(theta)",
                "States SI unit Weber (Wb)",
                "Gives dimensional formula [M L^2 T^-2 A^-1]"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 173}
        },
        {
            "question_id": "Q098",
            "question": "Derive the expression for motional EMF induced in a straight conductor moving in a uniform magnetic field.",
            "expected_answer": "When a straight conducting rod of length l moves with constant velocity v perpendicular to a uniform magnetic field B and perpendicular to its own length, free electrons experience Lorentz force F = q(v x B). This separates charges, building an electric field until qE = qvB. The induced motional EMF is epsilon = E * l = B * l * v.",
            "relevant_chunks": [
                "The motional emf induced across the ends of a rod of length l moving with speed v perpendicular to a magnetic field B is epsilon = B * l * v.",
                "This emf is generated due to the magnetic Lorentz force acting on the free electrons of the conductor."
            ],
            "judging_criteria": [
                "Provides motional EMF formula epsilon = B l v",
                "Explains Lorentz force on conduction electrons F = q(v x B)",
                "Specifies perpendicular orientation of v, B, and l"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 178}
        },
        {
            "question_id": "Q099",
            "question": "What are Eddy currents? Mention two practical applications and two disadvantages.",
            "expected_answer": "Eddy currents (or Foucault currents) are circulating induced electric currents set up in bulk pieces of conductors when they are subjected to changing magnetic flux. Applications: (1) Magnetic braking in trains, (2) Induction furnace for melting metals, (3) Electromagnetic damping in galvanometers. Disadvantages: (1) Unwanted Joule heating causing energy loss in transformer cores, (2) Insulation breakdown due to overheating.",
            "relevant_chunks": [
                "Eddy currents are circulating currents induced in bulk pieces of conductors when the magnetic flux linked with them changes.",
                "Applications include magnetic braking, induction furnace, and electromagnetic damping. Disadvantages include unwanted heat loss in electric motors and transformers."
            ],
            "judging_criteria": [
                "Defines eddy currents as closed circulating loops in bulk conductors",
                "Gives two valid applications (e.g. magnetic braking, induction furnace)",
                "Gives two disadvantages (heat loss in transformer cores, energy waste)"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 181}
        },
        {
            "question_id": "Q100",
            "question": "How are Eddy currents minimized in transformer cores?",
            "expected_answer": "Eddy currents are minimized by constructing the transformer core from thin laminations of ferromagnetic material (like silicon steel) insulated from one another by a coat of varnish. The laminations are arranged parallel to the magnetic field lines, breaking up the large circulating loops and drastically increasing the electrical resistance to eddy currents.",
            "relevant_chunks": [
                "Eddy currents are minimized by using laminated cores. The laminations are insulated from each other by lacquer.",
                "The plane of laminations is kept parallel to the magnetic field, restricting the circulation of eddy currents to small loops."
            ],
            "judging_criteria": [
                "Mentions using laminated cores insulated with varnish/lacquer",
                "Explains laminations break large current loops",
                "Notes laminations are arranged parallel to magnetic flux"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 182}
        },
        {
            "question_id": "Q101",
            "question": "Define self-inductance of a coil and state its SI unit.",
            "expected_answer": "Self-inductance (L) of a coil is the property of the coil by virtue of which it opposes any change in electric current flowing through itself by inducing a back EMF. It is defined as the total magnetic flux linkage per unit current: L = N * Phi / I, or as the magnitude of back EMF induced per unit rate of decrease of current: epsilon = -L * (dI/dt). Its SI unit is the Henry (H), where 1 H = 1 V s A^-1.",
            "relevant_chunks": [
                "Self-induction: The phenomenon where an opposing emf is induced in a coil when the current through it changes: epsilon = -L * (dI / dt).",
                "Self-inductance L = N * Phi / I. The SI unit of inductance is henry (H)."
            ],
            "judging_criteria": [
                "Defines L via flux linkage L = N Phi / I",
                "Defines L via back EMF epsilon = -L (dI/dt)",
                "States SI unit Henry (H)"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 184}
        },
        {
            "question_id": "Q102",
            "question": "Derive the self-inductance of a long air-core solenoid of length l, area A, and N turns.",
            "expected_answer": "For a long solenoid of length l, cross-sectional area A, and total turns N (turns per unit length n = N/l), the magnetic field inside is B = mu_0 * n * I. The total magnetic flux linkage is N * Phi = N * (B * A) = N * (mu_0 * (N/l) * I * A) = (mu_0 * N^2 * A / l) * I. Therefore, self-inductance is L = (mu_0 * N^2 * A) / l = mu_0 * n^2 * A * l.",
            "relevant_chunks": [
                "Self-inductance of a long solenoid: L = (mu_0 * N^2 * A) / l = mu_0 * n^2 * A * l, where n is turns per unit length and A is area."
            ],
            "judging_criteria": [
                "Shows derivation using B = mu_0 n I",
                "Derives total flux linkage N Phi = (mu_0 N^2 A / l) I",
                "Concludes L = mu_0 N^2 A / l = mu_0 n^2 A l"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 185}
        },
        {
            "question_id": "Q103",
            "question": "Define mutual inductance between two coils and state its SI unit.",
            "expected_answer": "Mutual inductance (M) between two coils is the property by which a change of current in one coil (primary) induces an EMF in an adjacent coil (secondary): epsilon_2 = -M * (dI_1 / dt). It is defined as the total magnetic flux linked with the secondary coil per unit current in the primary: M = N_2 * Phi_2 / I_1. Its SI unit is the Henry (H).",
            "relevant_chunks": [
                "Mutual inductance M between two coils relates induced emf in the secondary to rate of change of current in the primary: epsilon_2 = -M * (dI_1 / dt).",
                "M = (N_2 * Phi_2) / I_1. The SI unit is henry (H)."
            ],
            "judging_criteria": [
                "Defines M via flux linkage M = N2 Phi2 / I1",
                "Defines M via induced EMF epsilon2 = -M (dI1/dt)",
                "States SI unit Henry (H)"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 183}
        },
        {
            "question_id": "Q104",
            "question": "State the reciprocity theorem of mutual inductance for two coaxial solenoids.",
            "expected_answer": "The reciprocity theorem states that the mutual inductance of coil 2 with respect to coil 1 is equal to the mutual inductance of coil 1 with respect to coil 2: M_12 = M_21 = M. For two long coaxial solenoids of turns N1, N2, length l, and common area A, M = (mu_0 * N1 * N2 * A) / l.",
            "relevant_chunks": [
                "Reciprocity theorem: The mutual inductance M_12 of solenoid 1 with respect to solenoid 2 is equal to M_21: M_12 = M_21 = M = (mu_0 * n1 * n2 * pi * r1^2 * l)."
            ],
            "judging_criteria": [
                "States M_12 = M_21 = M",
                "Provides formula M = (mu_0 * N1 * N2 * A) / l",
                "Notes mutual inductance depends on geometry and relative orientation"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 183}
        },
        {
            "question_id": "Q105",
            "question": "Derive the energy stored in an inductor carrying a steady current I.",
            "expected_answer": "To establish a current I in an inductor of inductance L, work must be done against the back EMF epsilon = -L(dI/dt). The rate of work done is dW/dt = |epsilon| * I = L * I * (dI/dt). Integrating dW = L * I * dI from 0 to I gives the magnetic potential energy stored in the inductor: U = (1/2) * L * I^2.",
            "relevant_chunks": [
                "The energy stored in an inductor carrying current I is U = (1/2) * L * I^2.",
                "This energy is stored in the magnetic field created by the current."
            ],
            "judging_criteria": [
                "Shows work rate dW/dt = L I (dI/dt)",
                "Integrates to get U = (1/2) L I^2",
                "Notes energy is stored in the magnetic field"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 186}
        },
        {
            "question_id": "Q106",
            "question": "What is the magnetic energy density in a magnetic field B?",
            "expected_answer": "The magnetic energy density (magnetic energy stored per unit volume) in a region of magnetic field B in vacuum is u_B = B^2 / (2 * mu_0).",
            "relevant_chunks": [
                "The magnetic energy density (energy per unit volume) in a magnetic field B is u_B = B^2 / (2 * mu_0)."
            ],
            "judging_criteria": [
                "Provides formula u_B = B^2 / (2 * mu_0)",
                "Defines as magnetic energy per unit volume",
                "Identifies B as magnetic field and mu_0 as vacuum permeability"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 186}
        },
        {
            "question_id": "Q107",
            "question": "Why is self-inductance called the electrical inertia of a circuit?",
            "expected_answer": "Self-inductance plays the same role in an electrical circuit that mass (inertia) plays in mechanics. According to Lenz's law, self-inductance opposes any growth or decay of electric current in the circuit by generating an opposing back EMF, meaning work must be done to establish or stop a current.",
            "relevant_chunks": [
                "Self-inductance plays the role of inertia. It is the electrical analogue of mass in mechanics, opposing growth and decay of current in the circuit."
            ],
            "judging_criteria": [
                "Analogy to mass/inertia in mechanics",
                "Explains opposition to both growth and decay of current",
                "Mentions back EMF generation"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 184}
        },
        {
            "question_id": "Q108",
            "question": "Explain the working principle and peak EMF of an AC generator.",
            "expected_answer": "An AC generator works on the principle of electromagnetic induction. A rectangular coil of N turns and area A rotates with constant angular velocity omega in a uniform magnetic field B. The magnetic flux changes continuously as Phi(t) = B * A * cos(omega * t). By Faraday's law, the induced EMF is epsilon = -N * (dPhi/dt) = N * B * A * omega * sin(omega * t) = epsilon_0 * sin(omega * t), where peak EMF is epsilon_0 = N * B * A * omega.",
            "relevant_chunks": [
                "An AC generator converts mechanical energy into electrical energy based on electromagnetic induction.",
                "Induced emf is epsilon = epsilon_0 sin(omega * t), where peak emf is epsilon_0 = N * B * A * omega."
            ],
            "judging_criteria": [
                "States principle of electromagnetic induction",
                "Gives sinusoidal formula epsilon = epsilon_0 sin(omega * t)",
                "Defines peak EMF epsilon_0 = N * B * A * omega"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 187}
        },
        {
            "question_id": "Q109",
            "question": "What is the induced EMF across the ends of a metal rod of length l rotating with angular speed omega in a uniform perpendicular magnetic field B?",
            "expected_answer": "When a metal rod of length l rotates with one end fixed at angular velocity omega in a plane perpendicular to uniform magnetic field B, the area swept per unit time is dA/dt = (1/2) * l^2 * omega. The rate of change of magnetic flux gives an induced EMF epsilon = B * (dA/dt) = (1/2) * B * omega * l^2.",
            "relevant_chunks": [
                "The induced emf in a rod rotating with angular velocity omega about one end perpendicular to magnetic field B is epsilon = (1/2) * B * omega * l^2."
            ],
            "judging_criteria": [
                "Calculates swept area rate dA/dt = (1/2) l^2 omega",
                "Provides formula epsilon = (1/2) B omega l^2",
                "Specifies perpendicular field orientation"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 179}
        },
        {
            "question_id": "Q110",
            "question": "What are the three ways by which magnetic flux through a coil can be changed to induce an EMF?",
            "expected_answer": "Since magnetic flux is Phi_B = B * A * cos(theta), an EMF can be induced by: (1) Changing the magnitude of the magnetic field B with time (e.g. transformer action), (2) Changing the effective area A of the coil within the field (e.g. motional EMF), (3) Changing the orientation angle theta between the magnetic field and the normal to the coil (e.g. rotating coil in an AC generator).",
            "relevant_chunks": [
                "Magnetic flux can be changed by: (1) changing magnetic field B, (2) changing the area of the coil A, or (3) changing the angle theta between B and the normal to the coil."
            ],
            "judging_criteria": [
                "States changing magnetic field B",
                "States changing effective area A",
                "States changing orientation angle theta (rotating coil)"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 175}
        },
        {
            "question_id": "Q111",
            "question": "What is the relation between mutual inductance M and self-inductances L1 and L2 of two coils?",
            "expected_answer": "The mutual inductance M between two coils of self-inductances L1 and L2 is given by M = k * sqrt(L1 * L2), where k is the coupling coefficient (0 <= k <= 1). For perfect magnetic coupling where all flux of one coil links the other, k = 1 and M = sqrt(L1 * L2).",
            "relevant_chunks": [
                "The mutual inductance is related to self-inductances by M = k * sqrt(L1 * L2), where k is the coupling constant. For ideal coupling, k = 1."
            ],
            "judging_criteria": [
                "Provides formula M = k * sqrt(L1 * L2)",
                "Defines k as coupling coefficient (0 to 1)",
                "Notes k = 1 for ideal/perfect coupling"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 185}
        },
        {
            "question_id": "Q112",
            "question": "State the condition under which motional EMF is induced without change in area of a circuit.",
            "expected_answer": "Motional EMF is induced across any conductor moving through a magnetic field whenever charges inside the conductor experience a component of Lorentz force along the length of the conductor (F = q(v x B)). This occurs even if the circuit does not change enclosed area, as long as the line integral of (v x B) . dl along the conductor is non-zero.",
            "relevant_chunks": [
                "Motional emf is produced even in an open conductor moving in a magnetic field because Lorentz force separates charges across its ends: epsilon = integral (v x B) . dl."
            ],
            "judging_criteria": [
                "Explains Lorentz force separation of charges in moving conductor",
                "Provides formula epsilon = integral (v x B) . dl",
                "Notes it occurs in open moving conductors without area change"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 178}
        },
        {
            "question_id": "Q113",
            "question": "Why does a metallic plate oscillating between the poles of a strong magnet come to rest quickly?",
            "expected_answer": "As the metallic plate enters and leaves the magnetic field, changing magnetic flux induces strong circulating Eddy currents within the plate. According to Lenz's law, these eddy currents produce a magnetic force that opposes the motion of the plate (electromagnetic damping), dissipating its kinetic energy into Joule heat and bringing it rapidly to rest.",
            "relevant_chunks": [
                "When a copper plate swings between the poles of a magnet, eddy currents induced in it oppose the motion (Lenz's law). The plate quickly comes to rest due to electromagnetic damping."
            ],
            "judging_criteria": [
                "Identifies induction of eddy currents in the plate",
                "Applies Lenz's law to explain opposing damping force",
                "Mentions conversion of mechanical energy into heat"
            ],
            "source": {"chapter": "ELECTROMAGNETIC INDUCTION", "page": 181}
        }
    ]
    questions.extend(ch6)
    
    # -------------------------------------------------------------
    # Chapter 7: Alternating Current (Q114 - Q132) - 19 questions
    # -------------------------------------------------------------
    ch7 = [
        {
            "question_id": "Q114",
            "question": "Define root-mean-square (rms) value of an alternating current and write its relation to peak current.",
            "expected_answer": "The root-mean-square (rms) or effective value of an alternating current is defined as that steady direct current which produces the same heating effect in a given resistor over a complete cycle as is produced by the alternating current. For sinusoidal AC, I_rms = I_0 / sqrt(2) approx 0.707 * I_0, where I_0 is the peak current.",
            "relevant_chunks": [
                "The root-mean-square (rms) current I_rms is defined such that the average power dissipated is P = I_rms^2 * R. For sinusoidal AC, I_rms = I_0 / sqrt(2) = 0.707 * I_0."
            ],
            "judging_criteria": [
                "Defines rms current based on equivalent Joule heating effect",
                "Provides relation I_rms = I_0 / sqrt(2)",
                "States numerical factor approx 0.707"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 196}
        },
        {
            "question_id": "Q115",
            "question": "What is the phase relationship between voltage and current in a purely inductive AC circuit?",
            "expected_answer": "In a purely inductive AC circuit, current lags behind the applied voltage by a phase angle of pi/2 radians (90 degrees), or voltage leads current by 90 degrees. If v = v_0 * sin(omega * t), then i = i_0 * sin(omega * t - pi/2).",
            "relevant_chunks": [
                "In a purely inductive circuit, current lags voltage by pi/2 or one-quarter of a cycle: i = i_0 * sin(omega * t - pi/2) when v = v_0 * sin(omega * t)."
            ],
            "judging_criteria": [
                "States current lags voltage by 90 deg / pi/2 radians",
                "Provides equations v = v_0 sin(omega t) and i = i_0 sin(omega t - pi/2)",
                "Mentions inductive reactance X_L = omega L"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 198}
        },
        {
            "question_id": "Q116",
            "question": "What is the phase relationship between voltage and current in a purely capacitive AC circuit?",
            "expected_answer": "In a purely capacitive AC circuit, current leads the applied voltage by a phase angle of pi/2 radians (90 degrees), or voltage lags behind current by 90 degrees. If v = v_0 * sin(omega * t), then i = i_0 * sin(omega * t + pi/2).",
            "relevant_chunks": [
                "In a purely capacitive circuit, the current leads the voltage by pi/2: i = i_0 * sin(omega * t + pi/2) for v = v_0 * sin(omega * t)."
            ],
            "judging_criteria": [
                "States current leads voltage by 90 deg / pi/2 radians",
                "Provides equations v = v_0 sin(omega t) and i = i_0 sin(omega t + pi/2)",
                "Mentions capacitive reactance X_C = 1 / (omega C)"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 201}
        },
        {
            "question_id": "Q117",
            "question": "Define inductive reactance (X_L) and capacitive reactance (X_C) and state their dependence on frequency.",
            "expected_answer": "Inductive reactance X_L = omega * L = 2 * pi * f * L is the opposition offered by an inductor to AC; it is directly proportional to frequency f (blocks high frequencies, passes DC). Capacitive reactance X_C = 1 / (omega * C) = 1 / (2 * pi * f * C) is the opposition offered by a capacitor; it is inversely proportional to frequency f (blocks DC where f=0, passes high frequencies). Both have the SI unit Ohm (Omega).",
            "relevant_chunks": [
                "Inductive reactance X_L = omega * L = 2 * pi * f * L is proportional to frequency.",
                "Capacitive reactance X_C = 1 / (omega * C) = 1 / (2 * pi * f * C) is inversely proportional to frequency. Both have units of ohms."
            ],
            "judging_criteria": [
                "Gives formulas X_L = 2 pi f L and X_C = 1 / (2 pi f C)",
                "Explains X_L increases with f while X_C decreases with f",
                "States SI unit Ohm for both"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 199}
        },
        {
            "question_id": "Q118",
            "question": "Derive the impedance of a series LCR AC circuit.",
            "expected_answer": "In a series LCR circuit with resistance R, inductance L, and capacitance C connected to v = v_0 * sin(omega * t), the voltages are V_R in phase with current, V_L leading by 90 deg, and V_C lagging by 90 deg. Using phasor addition, the net voltage is V = sqrt(V_R^2 + (V_L - V_C)^2) = I * sqrt(R^2 + (X_L - X_C)^2). Thus, the impedance Z is Z = sqrt(R^2 + (X_L - X_C)^2) = sqrt(R^2 + (omega * L - 1 / (omega * C))^2).",
            "relevant_chunks": [
                "Impedance of a series LCR circuit: Z = sqrt(R^2 + (X_L - X_C)^2) = sqrt(R^2 + (omega * L - 1 / (omega * C))^2).",
                "The phase angle phi between voltage and current is given by tan(phi) = (X_L - X_C) / R."
            ],
            "judging_criteria": [
                "Shows phasor addition V = sqrt(V_R^2 + (V_L - V_C)^2)",
                "Derives impedance formula Z = sqrt(R^2 + (X_L - X_C)^2)",
                "Gives phase relation tan(phi) = (X_L - X_C) / R"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 204}
        },
        {
            "question_id": "Q119",
            "question": "What is electrical resonance in a series LCR circuit and derive the resonant frequency formula?",
            "expected_answer": "Resonance in a series LCR circuit is the phenomenon where the current amplitude reaches its maximum value at a specific driving frequency. This occurs when inductive reactance equals capacitive reactance: X_L = X_C, or omega_0 * L = 1 / (omega_0 * C). The resonant angular frequency is omega_0 = 1 / sqrt(L * C), and linear resonant frequency is f_0 = 1 / (2 * pi * sqrt(L * C)). At resonance, impedance is minimum (Z = R) and current is in phase with voltage.",
            "relevant_chunks": [
                "Resonance occurs when X_L = X_C, i.e., omega_0 * L = 1 / (omega_0 * C).",
                "Resonant frequency is omega_0 = 1 / sqrt(L * C). At resonance, impedance is minimum and equal to R, so current amplitude is maximum: I_max = V_0 / R."
            ],
            "judging_criteria": [
                "States condition X_L = X_C",
                "Derives formula omega_0 = 1 / sqrt(LC) and f_0 = 1 / (2 pi sqrt(LC))",
                "Notes impedance is minimum (Z = R) and current is maximum"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 206}
        },
        {
            "question_id": "Q120",
            "question": "Define Quality factor (Q-factor) and sharpness of resonance of an LCR circuit.",
            "expected_answer": "The Quality factor (Q-factor) measures the sharpness of resonance in an LCR circuit. It is defined as the ratio of resonant angular frequency omega_0 to bandwidth 2*Delta_omega: Q = omega_0 / (2 * Delta_omega) = (omega_0 * L) / R = (1 / R) * sqrt(L / C). A higher Q-factor indicates a narrower bandwidth, sharper resonance, and better selectivity in radio tuning circuits.",
            "relevant_chunks": [
                "The sharpness of resonance is described by the quality factor Q: Q = omega_0 / (2 * Delta_omega) = (omega_0 * L) / R = (1 / R) * sqrt(L / C).",
                "Higher Q means sharper resonance and better selectivity of the tuning circuit."
            ],
            "judging_criteria": [
                "Defines Q = omega_0 / (2 * Delta_omega)",
                "Provides formula Q = (1 / R) * sqrt(L / C)",
                "Relates high Q to sharp resonance and tuning selectivity"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 208}
        },
        {
            "question_id": "Q121",
            "question": "Define power factor of an AC circuit and write its formula.",
            "expected_answer": "The power factor of an AC circuit is the cosine of the phase angle phi between the applied voltage and current: power factor = cos(phi) = R / Z, where R is resistance and Z is impedance. The average power dissipated is P_avg = V_rms * I_rms * cos(phi). For a pure resistor, cos(phi) = 1 (maximum power); for pure L or C, cos(phi) = 0 (zero power dissipation).",
            "relevant_chunks": [
                "The average power dissipated in an AC circuit is P = V_rms * I_rms * cos(phi), where cos(phi) = R / Z is called the power factor.",
                "For pure inductor or capacitor, phi = pi/2, so power factor cos(phi) = 0 and no power is dissipated."
            ],
            "judging_criteria": [
                "Defines power factor as cos(phi) = R / Z",
                "Gives power equation P = V_rms * I_rms * cos(phi)",
                "Notes power factor is 1 for pure R and 0 for pure L or C"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 210}
        },
        {
            "question_id": "Q122",
            "question": "What is wattless current?",
            "expected_answer": "Wattless current is the component of alternating current that consumes zero net electrical power over a complete cycle. It occurs in a purely inductive or purely capacitive circuit (or in any circuit where current is at a phase angle of pi/2 with voltage). Since phi = 90 deg, the power factor cos(phi) = 0, and average power P_avg = V_rms * I_rms * cos(90) = 0.",
            "relevant_chunks": [
                "The current in a purely inductive or capacitive circuit for which the power consumed is zero is called wattless current, because power factor cos(pi/2) = 0."
            ],
            "judging_criteria": [
                "Defines wattless current as current dissipating zero average power",
                "Identifies phase difference phi = 90 deg / pi/2",
                "Applies formula P = V I cos(90) = 0"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 211}
        },
        {
            "question_id": "Q123",
            "question": "Explain the principle, construction, and working of an electrical transformer.",
            "expected_answer": "A transformer is a device used to change (step up or step down) alternating voltage. It works on the principle of mutual induction between two magnetically coupled coils wound on a laminated soft iron core. When alternating voltage V_p is applied to primary turns N_p, changing flux induces voltage V_s in secondary turns N_s: V_s / V_p = N_s / N_p = I_p / I_s = k (transformation ratio).",
            "relevant_chunks": [
                "A transformer works on the principle of mutual induction between two coils.",
                "The transformer equation is V_s / V_p = N_s / N_p = I_p / I_s. In a step-up transformer N_s > N_p (V_s > V_p), and in step-down N_s < N_p (V_s < V_p)."
            ],
            "judging_criteria": [
                "States principle of mutual induction",
                "Gives equation V_s / V_p = N_s / N_p = I_p / I_s",
                "Distinguishes step-up (N_s > N_p) and step-down (N_s < N_p)"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 213}
        },
        {
            "question_id": "Q124",
            "question": "What are the four main energy losses in a transformer and how are they minimized?",
            "expected_answer": "(1) Flux leakage: minimized by winding primary and secondary coils over each other. (2) Copper loss (Joule heating in windings): minimized by using thick copper wire. (3) Eddy current loss (iron loss in core): minimized by using a laminated soft iron core. (4) Hysteresis loss: minimized by using a soft iron core material with high permeability and narrow hysteresis loop.",
            "relevant_chunks": [
                "Energy losses in transformers: (1) Flux leakage minimized by interleaving windings, (2) Resistance of windings (copper loss) minimized by thick wire, (3) Eddy currents minimized by laminated core, (4) Hysteresis loss minimized by soft iron core."
            ],
            "judging_criteria": [
                "Lists all four losses: flux leakage, copper loss, eddy current loss, hysteresis loss",
                "Explains mitigation for each loss",
                "Mentions laminated soft iron core and thick copper windings"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 215}
        },
        {
            "question_id": "Q125",
            "question": "What are LC oscillations and what is the expression for their frequency?",
            "expected_answer": "When a charged capacitor of capacitance C is connected across an inductor of inductance L with negligible resistance, electrical energy oscillates periodically between the electric field of the capacitor (U_E = q^2 / (2C)) and the magnetic field of the inductor (U_B = (1/2) L I^2). The frequency of these undamped LC oscillations is omega_0 = 1 / sqrt(L * C) or f = 1 / (2 * pi * sqrt(L * C)).",
            "relevant_chunks": [
                "When a capacitor is charged and connected to an inductor, electrical energy oscillates between the electric field of the capacitor and magnetic field of the inductor.",
                "The natural frequency of LC oscillations is omega_0 = 1 / sqrt(L * C)."
            ],
            "judging_criteria": [
                "Describes energy exchange between capacitor electric field and inductor magnetic field",
                "Provides frequency formula omega_0 = 1 / sqrt(LC) or f = 1 / (2 pi sqrt(LC))",
                "Notes analogy to a mechanical harmonic oscillator"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 211}
        },
        {
            "question_id": "Q126",
            "question": "Why does a capacitor block direct current (DC) while an inductor passes it easily?",
            "expected_answer": "For direct current (DC), the frequency is zero (f = 0, omega = 0). Capacitive reactance is X_C = 1 / (2 * pi * f * C) -> infinity; hence, a capacitor offers infinite opposition to DC, completely blocking it. For an inductor, inductive reactance is X_L = 2 * pi * f * L = 0 for f = 0; hence, an ideal inductor offers zero opposition to DC, allowing it to pass without reactance.",
            "relevant_chunks": [
                "For direct current, f = 0. Therefore, X_C = 1 / (2 * pi * f * C) approaches infinity, meaning a capacitor blocks DC.",
                "For an inductor, X_L = 2 * pi * f * L = 0 for f = 0, so an inductor easily passes DC."
            ],
            "judging_criteria": [
                "Identifies DC frequency f = 0",
                "Shows X_C = infinity blocks DC",
                "Shows X_L = 0 passes DC"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 201}
        },
        {
            "question_id": "Q127",
            "question": "What is a phasor and a phasor diagram in AC theory?",
            "expected_answer": "A phasor is a vector that rotates about the origin with an angular speed equal to the angular frequency omega of the AC quantity. Its length represents the peak value (amplitude) of the alternating voltage or current, and its projection on the vertical axis represents the instantaneous value. A phasor diagram is a diagram showing phasors and their relative phase angles.",
            "relevant_chunks": [
                "A phasor is a vector which rotates about the origin with angular speed omega, representing a sinusoidally varying quantity.",
                "The length of the phasor represents the amplitude, and its projection on the vertical axis gives the instantaneous value."
            ],
            "judging_criteria": [
                "Defines phasor as a rotating vector with angular speed omega",
                "Explains length represents peak amplitude",
                "Explains projection represents instantaneous value"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 197}
        },
        {
            "question_id": "Q128",
            "question": "What is the average power dissipated over a full cycle in a purely inductive and purely capacitive circuit?",
            "expected_answer": "The average power dissipated over a complete cycle in both a purely inductive circuit and a purely capacitive circuit is zero. In both cases, the phase angle between voltage and current is phi = pi/2 (90 degrees). The power factor is cos(pi/2) = 0, so P_avg = V_rms * I_rms * cos(pi/2) = 0. Energy absorbed in one quarter-cycle is returned to the source in the next quarter-cycle.",
            "relevant_chunks": [
                "In a purely inductive or capacitive circuit, phi = pi/2, so average power over a complete cycle is P = V_rms * I_rms * cos(pi/2) = 0.",
                "The energy absorbed from the source during one quarter cycle is returned during the next quarter cycle."
            ],
            "judging_criteria": [
                "States average power is zero",
                "Shows calculation P = V I cos(pi/2) = 0",
                "Explains energy exchange between source and circuit elements"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 200}
        },
        {
            "question_id": "Q129",
            "question": "Can a transformer be used to step up or step down direct current (DC) voltage? Explain.",
            "expected_answer": "No, a transformer cannot work on direct current (DC). Transformers operate on the principle of mutual induction, which requires a continuously changing magnetic flux (dPhi/dt != 0) linked with the secondary winding. Since DC voltage produces a constant current and steady magnetic flux (dPhi/dt = 0), no EMF is induced in the secondary coil, and the primary winding may overheat and burn out due to low DC resistance.",
            "relevant_chunks": [
                "A transformer cannot step up or step down DC voltage because DC produces a steady magnetic field, meaning dPhi/dt = 0.",
                "With no change in flux, zero emf is induced in the secondary winding."
            ],
            "judging_criteria": [
                "States no (cannot be used with DC)",
                "Explains DC produces constant flux (dPhi/dt = 0)",
                "Concludes zero induced EMF in secondary coil"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 214}
        },
        {
            "question_id": "Q130",
            "question": "What is the peak voltage of a domestic 220 V AC supply?",
            "expected_answer": "The rated domestic AC supply of 220 V represents the root-mean-square value (V_rms = 220 V). The peak voltage (voltage amplitude V_0) is given by V_0 = V_rms * sqrt(2) = 220 * 1.414 approx 311 Volts.",
            "relevant_chunks": [
                "The domestic power supply rated as 220 V is the rms value. The peak voltage is V_0 = sqrt(2) * V_rms = 1.414 * 220 V approx 311 V."
            ],
            "judging_criteria": [
                "Identifies 220 V as V_rms",
                "Uses relation V_0 = V_rms * sqrt(2)",
                "Calculates numerical peak value approx 311 V"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 196}
        },
        {
            "question_id": "Q131",
            "question": "In a series LCR circuit, when is the current in phase with, leading, or lagging the applied voltage?",
            "expected_answer": "The phase angle is given by tan(phi) = (X_L - X_C) / R. (1) If X_L = X_C (resonance), phi = 0; current is in phase with voltage. (2) If X_L > X_C (inductive dominant), phi > 0; current lags the voltage by angle phi. (3) If X_C > X_L (capacitive dominant), phi < 0; current leads the voltage by angle phi.",
            "relevant_chunks": [
                "From tan(phi) = (X_L - X_C) / R: if X_L = X_C, phi = 0 and current is in phase with voltage; if X_L > X_C, current lags voltage; if X_C > X_L, current leads voltage."
            ],
            "judging_criteria": [
                "Identifies X_L = X_C: in phase (phi = 0)",
                "Identifies X_L > X_C: current lags voltage",
                "Identifies X_C > X_L: current leads voltage"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 205}
        },
        {
            "question_id": "Q132",
            "question": "What is the relationship between bandwidth and selectivity in a tuning circuit?",
            "expected_answer": "Selectivity is the ability of a resonant tuning circuit to accept a desired signal frequency while rejecting all adjacent unwanted frequencies. Bandwidth 2*Delta_omega is the frequency interval between half-power points where current is at least I_max / sqrt(2). Smaller bandwidth means narrower resonance peak, higher Q-factor, and higher (better) selectivity.",
            "relevant_chunks": [
                "Selectivity of an LCR circuit is inversely proportional to its bandwidth 2 * Delta_omega = R / L.",
                "A smaller bandwidth means sharper resonance and better selectivity."
            ],
            "judging_criteria": [
                "Defines selectivity as discrimination of frequencies",
                "Relates selectivity inversely to bandwidth",
                "Notes smaller bandwidth gives sharper resonance and higher selectivity"
            ],
            "source": {"chapter": "ALTERNATING CURRENT", "page": 208}
        }
    ]
    questions.extend(ch7)
    
    # -------------------------------------------------------------
    # Chapter 8: Electromagnetic Waves (Q133 - Q150) - 18 questions
    # -------------------------------------------------------------
    ch8 = [
        {
            "question_id": "Q133",
            "question": "What is displacement current and why did Maxwell introduce it?",
            "expected_answer": "Displacement current (I_d) is that current which arises due to a time-varying electric field or electric flux: I_d = epsilon_0 * (dPhi_E / dt). Maxwell introduced it to resolve the inconsistency in Ampere's Circuital Law for non-steady currents (such as during charging/discharging of a capacitor), ensuring continuity of total current (conduction + displacement).",
            "relevant_chunks": [
                "Displacement current I_d is defined as I_d = epsilon_0 * (dPhi_E / dt), where Phi_E is electric flux.",
                "Maxwell introduced it to remove the inconsistency in Ampere's circuital law when applied to a charging capacitor, maintaining continuity of current."
            ],
            "judging_criteria": [
                "Defines formula I_d = epsilon_0 * (dPhi_E / dt)",
                "Explains inconsistency of Ampere's law for charging capacitor",
                "Explains role in maintaining current continuity"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 218}
        },
        {
            "question_id": "Q134",
            "question": "State the Ampere-Maxwell Law in mathematical form.",
            "expected_answer": "The Ampere-Maxwell Law states that the line integral of magnetic field B around any closed loop equals mu_0 times the sum of conduction current (I_c) and displacement current (I_d): closed_integral(B . dl) = mu_0 * (I_c + I_d) = mu_0 * I_c + mu_0 * epsilon_0 * (dPhi_E / dt).",
            "relevant_chunks": [
                "The Ampere-Maxwell law is: oint B . dl = mu_0 * (I_c + I_d) = mu_0 * I_c + mu_0 * epsilon_0 * (dPhi_E / dt)."
            ],
            "judging_criteria": [
                "Provides the equation oint B . dl = mu_0 (I_c + I_d)",
                "Expands I_d as epsilon_0 (dPhi_E / dt)",
                "Identifies both conduction and displacement currents"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 220}
        },
        {
            "question_id": "Q135",
            "question": "What are the four fundamental Maxwell's equations in electrodynamics?",
            "expected_answer": "(1) Gauss's Law in electrostatics: oint E . dS = q / epsilon_0. (2) Gauss's Law in magnetism: oint B . dS = 0. (3) Faraday's Law of induction: oint E . dl = -dPhi_B / dt. (4) Ampere-Maxwell Law: oint B . dl = mu_0 * I_c + mu_0 * epsilon_0 * (dPhi_E / dt).",
            "relevant_chunks": [
                "Maxwell's equations: (1) oint E . dS = q / epsilon_0, (2) oint B . dS = 0, (3) oint E . dl = -dPhi_B / dt, (4) oint B . dl = mu_0 * I_c + mu_0 * epsilon_0 * dPhi_E / dt."
            ],
            "judging_criteria": [
                "Lists all 4 equations accurately",
                "Names each physical law correctly",
                "Includes displacement current in 4th equation"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 221}
        },
        {
            "question_id": "Q136",
            "question": "How are electromagnetic waves produced?",
            "expected_answer": "Electromagnetic waves are produced by accelerated or oscillating electric charges. An oscillating charge produces an oscillating electric field in space, which creates an oscillating magnetic field, which in turn regenerates an oscillating electric field, producing a self-sustaining electromagnetic wave propagating through space.",
            "relevant_chunks": [
                "Accelerated charges produce electromagnetic waves. An oscillating charge produces an oscillating electric field which produces an oscillating magnetic field, propagating as an EM wave."
            ],
            "judging_criteria": [
                "Identifies accelerated or oscillating charges as source",
                "Explains mutual regeneration of electric and magnetic fields",
                "Notes stationary or steady charges do not produce EM waves"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 222}
        },
        {
            "question_id": "Q137",
            "question": "Explain the transverse nature of electromagnetic waves.",
            "expected_answer": "Electromagnetic waves are transverse waves because both the oscillating electric field vector E and oscillating magnetic field vector B are perpendicular to each other and perpendicular to the direction of wave propagation (direction of wave velocity v is along E x B).",
            "relevant_chunks": [
                "Electromagnetic waves are transverse in nature: electric and magnetic fields are perpendicular to each other and to the direction of propagation."
            ],
            "judging_criteria": [
                "States E is perpendicular to B",
                "States both E and B are perpendicular to propagation direction",
                "Defines propagation along E x B"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 224}
        },
        {
            "question_id": "Q138",
            "question": "Write the expression for the speed of electromagnetic waves in vacuum and in a medium.",
            "expected_answer": "In vacuum, the speed of electromagnetic waves is c = 1 / sqrt(mu_0 * epsilon_0) approx 3 x 10^8 m/s. In a material medium of permittivity epsilon and permeability mu, the speed is v = 1 / sqrt(mu * epsilon) = c / sqrt(mu_r * epsilon_r) = c / n, where n is the refractive index.",
            "relevant_chunks": [
                "In free space, speed of EM waves is c = 1 / sqrt(mu_0 * epsilon_0) approx 3 x 10^8 m s^-1.",
                "In a material medium, speed is v = 1 / sqrt(mu * epsilon) = c / n."
            ],
            "judging_criteria": [
                "Gives vacuum speed c = 1 / sqrt(mu_0 * epsilon_0)",
                "Gives medium speed v = 1 / sqrt(mu * epsilon)",
                "Connects to refractive index v = c / n"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 223}
        },
        {
            "question_id": "Q139",
            "question": "What is the relation between the amplitudes of electric and magnetic fields in an electromagnetic wave?",
            "expected_answer": "In an electromagnetic wave in vacuum, the amplitudes of electric field E_0 and magnetic field B_0 are related by the speed of light: E_0 / B_0 = c, or B_0 = E_0 / c.",
            "relevant_chunks": [
                "The amplitudes of electric and magnetic fields in an electromagnetic wave are related by E_0 / B_0 = c."
            ],
            "judging_criteria": [
                "Provides the relation E_0 / B_0 = c",
                "Identifies c as speed of light",
                "Notes electric field amplitude is much larger in magnitude in SI units"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 224}
        },
        {
            "question_id": "Q140",
            "question": "What is radiation pressure and how is it related to energy density?",
            "expected_answer": "Electromagnetic waves carry momentum (p = U / c). When an electromagnetic wave strikes a surface, it exerts a mechanical pressure known as radiation pressure. For total absorption of energy U incident normally on area A in time t, radiation pressure is P_rad = I / c = u, where I is wave intensity and u is energy density. For complete reflection, P_rad = 2*I / c = 2*u.",
            "relevant_chunks": [
                "An electromagnetic wave carries momentum p = U / c.",
                "The pressure exerted by the wave on a surface is radiation pressure: P = I / c for complete absorption and 2I / c for complete reflection."
            ],
            "judging_criteria": [
                "Defines momentum of EM wave p = U / c",
                "Gives radiation pressure P = I / c for complete absorption",
                "Gives radiation pressure P = 2I / c for complete reflection"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 225}
        },
        {
            "question_id": "Q141",
            "question": "Arrange the components of the electromagnetic spectrum in order of increasing frequency.",
            "expected_answer": "In order of increasing frequency (or decreasing wavelength): Radio waves < Microwaves < Infrared rays < Visible light < Ultraviolet rays < X-rays < Gamma rays.",
            "relevant_chunks": [
                "The electromagnetic spectrum in order of increasing frequency: radio waves, microwaves, infrared, visible, ultraviolet, X-rays, and gamma rays."
            ],
            "judging_criteria": [
                "Lists all 7 spectral regions in exact correct order",
                "States Radio waves have lowest frequency",
                "States Gamma rays have highest frequency"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 228}
        },
        {
            "question_id": "Q142",
            "question": "How are microwaves produced and state two practical applications.",
            "expected_answer": "Microwaves (wavelength ~1 mm to 0.1 m) are produced by special vacuum tubes such as klystrons, magnetrons, and Gunn diodes. Applications: (1) Radar systems for aircraft navigation and speed detection, (2) Microwave ovens for heating food by resonance with water molecules.",
            "relevant_chunks": [
                "Microwaves are produced by special vacuum tubes like klystrons, magnetrons, and Gunn diodes.",
                "They are used in radar systems for aircraft navigation and in microwave ovens."
            ],
            "judging_criteria": [
                "Mentions source: klystrons, magnetrons, or Gunn diodes",
                "Mentions radar systems application",
                "Mentions microwave ovens application"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 229}
        },
        {
            "question_id": "Q143",
            "question": "Why are infrared waves called heat waves? State two applications.",
            "expected_answer": "Infrared waves are called heat waves because water molecules and other atoms in most materials readily absorb infrared radiation, increasing their thermal kinetic energy and raising the temperature of the object. Applications: (1) Infrared remote controls for electronic appliances, (2) Thermal imaging and greenhouse heating.",
            "relevant_chunks": [
                "Infrared waves are produced by hot bodies and molecules and are often called heat waves because water molecules readily absorb them, increasing thermal motion.",
                "Applications include remote control switches, greenhouse warming, and physical therapy."
            ],
            "judging_criteria": [
                "Explains absorption by molecules causes heating/thermal motion",
                "Mentions production by hot bodies",
                "Provides two applications (remotes, greenhouse, thermal imaging)"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 230}
        },
        {
            "question_id": "Q144",
            "question": "What is the role of the ozone layer in the atmosphere regarding ultraviolet radiation?",
            "expected_answer": "The stratospheric ozone layer absorbs harmful ultraviolet (UV) radiation coming from the Sun, particularly UV-B and UV-C rays. This prevents harmful ionizing radiation from reaching the Earth's surface, protecting living organisms from skin cancer, eye cataracts, and DNA damage.",
            "relevant_chunks": [
                "The ozone layer in the stratosphere absorbs harmful ultraviolet radiation from the sun, preventing it from reaching the Earth's surface where it could cause skin cancer and harm cellular life."
            ],
            "judging_criteria": [
                "Identifies ozone in stratosphere absorbs UV radiation",
                "Explains protection of living organisms",
                "Mentions prevention of skin cancer or biological damage"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 230}
        },
        {
            "question_id": "Q145",
            "question": "How are X-rays produced and state two major applications.",
            "expected_answer": "X-rays (wavelength ~10 nm to 10^-4 nm) are produced by bombarding a high atomic number metal target (such as tungsten) with energetic high-speed electrons in an X-ray tube. Applications: (1) Diagnostic medical radiography (detecting bone fractures), (2) Studying crystal structures through X-ray diffraction.",
            "relevant_chunks": [
                "X-rays are produced by bombarding a metal target with high energy electrons.",
                "They are used as a diagnostic tool in medicine (radiography) and as a probe for crystal structure analysis."
            ],
            "judging_criteria": [
                "Explains production: bombarding heavy metal target with high-speed electrons",
                "Gives medical radiography application (bone fractures)",
                "Gives scientific application (crystal structure / crystallography)"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 231}
        },
        {
            "question_id": "Q146",
            "question": "What are Gamma rays, how are they produced, and state one medical application.",
            "expected_answer": "Gamma rays are the highest frequency (shortest wavelength < 10^-10 m) electromagnetic waves. They are produced in nuclear reactions and by radioactive decay of unstable atomic nuclei. A major medical application is radiation therapy (radiotherapy) to destroy malignant cancer cells.",
            "relevant_chunks": [
                "Gamma rays are the highest frequency electromagnetic waves, produced in nuclear reactions and emitted by radioactive nuclei.",
                "They are used in medicine to destroy cancer cells."
            ],
            "judging_criteria": [
                "Identifies as highest frequency / shortest wavelength EM radiation",
                "Explains production by nuclear reactions and radioactive decay",
                "States cancer treatment / radiation therapy application"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 231}
        },
        {
            "question_id": "Q147",
            "question": "What is the greenhouse effect and which electromagnetic radiation is primarily responsible for it?",
            "expected_answer": "The greenhouse effect is the process by which radiation from the Sun warms the Earth's surface, and the Earth re-emits this energy as long-wavelength Infrared (IR) radiation. Greenhouse gases (CO2, methane, water vapor) trap this outgoing infrared radiation, warming the lower atmosphere. Infrared radiation is primarily responsible.",
            "relevant_chunks": [
                "The earth absorbs visible and UV light from the sun and re-radiates it as longer wavelength infrared radiation.",
                "Greenhouse gases trap this infrared radiation, maintaining the earth's surface temperature warm."
            ],
            "judging_criteria": [
                "Identifies infrared (IR) radiation as responsible",
                "Explains Earth re-radiates longer wavelength IR",
                "Explains trapping by greenhouse gases to warm the planet"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 230}
        },
        {
            "question_id": "Q148",
            "question": "What is the total energy density of an electromagnetic wave in vacuum?",
            "expected_answer": "The total energy density u of an electromagnetic wave is the sum of electric energy density u_E and magnetic energy density u_B: u = u_E + u_B = (1/2) * epsilon_0 * E^2 + B^2 / (2 * mu_0). Since u_E = u_B on average, the total average energy density is u = epsilon_0 * E_rms^2 = (1/2) * epsilon_0 * E_0^2 = B_0^2 / (2 * mu_0).",
            "relevant_chunks": [
                "The total average energy density of an EM wave is u = (1/2) * epsilon_0 * E_0^2 = B_0^2 / (2 * mu_0).",
                "The electric and magnetic energy densities are equal on average: u_E = u_B."
            ],
            "judging_criteria": [
                "States sum u = u_E + u_B",
                "Shows equality u_E = u_B on average",
                "Provides total average density u = (1/2) epsilon_0 E_0^2 = B_0^2 / (2 mu_0)"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 225}
        },
        {
            "question_id": "Q149",
            "question": "What is the wavelength range of the visible spectrum of electromagnetic waves?",
            "expected_answer": "The visible spectrum occupies a narrow band of the electromagnetic spectrum detectable by the human eye, with wavelengths ranging approximately from 400 nm (violet, 4 x 10^-7 m) to 700 nm (red, 7 x 10^-7 m).",
            "relevant_chunks": [
                "Visible light is the part of the EM spectrum detected by the human eye, running from about 400 nm (violet) to 700 nm (red)."
            ],
            "judging_criteria": [
                "States range approximately 400 nm to 700 nm",
                "Identifies 400 nm as violet",
                "Identifies 700 nm as red"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 230}
        },
        {
            "question_id": "Q150",
            "question": "Why do TV signals not get reflected by the ionosphere, and how are they transmitted over long distances?",
            "expected_answer": "TV signals use high frequencies (typically 54 MHz to 890 MHz). The ionosphere only reflects radio waves below a critical frequency (~30 MHz); higher frequency TV signals penetrate right through the ionosphere into space without reflection. Therefore, long-distance TV transmission requires tall transmission towers, ground repeater stations, or geostationary communication satellites.",
            "relevant_chunks": [
                "Frequencies higher than about 30 MHz penetrate the ionosphere and are not reflected.",
                "TV signals use high frequencies (100–200 MHz), so they require line-of-sight propagation with tall antenna towers or communication satellites."
            ],
            "judging_criteria": [
                "Explains TV frequencies exceed ionospheric reflection cutoff (~30 MHz)",
                "Explains penetration through ionosphere",
                "Mentions communication satellites or line-of-sight relay towers"
            ],
            "source": {"chapter": "ELECTROMAGNETIC WAVES", "page": 229}
        }
    ]
    questions.extend(ch8)
    
    return questions

if __name__ == "__main__":
    qs = get_part2_questions()
    print(f"Part 2 has {len(qs)} questions.")
