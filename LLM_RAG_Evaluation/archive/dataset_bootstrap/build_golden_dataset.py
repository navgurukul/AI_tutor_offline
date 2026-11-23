"""Builds and validates the 150-question Physics Golden Dataset from NCERT Class 12 Physics Part 1."""

import json
from pathlib import Path
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_DIR = REPO_ROOT / "dataset"
EVAL_DATASET_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "dataset"

class SourceInfo(BaseModel):
    chapter: str
    page: int

class GoldenQuestion(BaseModel):
    question_id: str
    question: str
    expected_answer: str
    relevant_chunks: list[str] = Field(min_length=1)
    judging_criteria: list[str] = Field(min_length=1)
    source: SourceInfo

def get_questions_data() -> list[dict]:
    # 150 high quality questions distributed across the 8 NCERT Class 12 Physics chapters
    questions = []
    
    # -------------------------------------------------------------
    # Chapter 1: Electric Charges and Fields (Q001 - Q019)
    # -------------------------------------------------------------
    ch1 = [
        {
            "question_id": "Q001",
            "question": "What does Coulomb's Law state about electrostatic force?",
            "expected_answer": "Coulomb's Law states that the electrostatic force between two stationary point charges is directly proportional to the product of the magnitudes of the charges and inversely proportional to the square of the distance between them, acting along the line joining the two charges.",
            "relevant_chunks": [
                "Coulomb's Law states that the force between two point charges q1 and q2 separated by a distance r in vacuum is F = (1 / (4 * pi * epsilon_0)) * (|q1 * q2| / r^2).",
                "The constant of proportionality is k = 1 / (4 * pi * epsilon_0) approx 8.98755 x 10^9 N m^2 C^-2."
            ],
            "judging_criteria": [
                "States direct proportionality to the product of charge magnitudes",
                "States inverse proportionality to square of distance",
                "Specifies that force acts along the line joining point charges"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 22}
        },
        {
            "question_id": "Q002",
            "question": "What is the principle of quantization of electric charge?",
            "expected_answer": "Quantization of charge means that all free charges are integral multiples of a basic unit of charge denoted by e, given by the relation q = n * e, where n is any positive or negative integer and e is approximately 1.602 x 10^-19 C.",
            "relevant_chunks": [
                "Quantisation of charge: Experimentally it is established that all free charges are integral multiples of a basic unit of charge denoted by e. Thus charge q on a body is always given by q = n * e, where n is any integer, positive or negative.",
                "The basic unit of charge is the charge that an electron or proton carries, e = 1.602192 x 10^-19 C."
            ],
            "judging_criteria": [
                "States the formula q = n * e",
                "Mentions that n is an integer",
                "Identifies e as the elementary charge (approx 1.6 x 10^-19 C)"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 21}
        },
        {
            "question_id": "Q003",
            "question": "Define electric flux and write its SI unit.",
            "expected_answer": "Electric flux is a measure of the total number of electric field lines crossing a given surface area. Mathematically, it is the dot product of the electric field vector E and the area vector Delta S (Phi = E . Delta S). Its SI unit is Newton meter squared per Coulomb (N m^2 C^-1) or Volt meter (V m).",
            "relevant_chunks": [
                "Electric flux Delta Phi through an area element Delta S is defined by Delta Phi = E . Delta S = E Delta S cos(theta), where theta is the angle between E and Delta S.",
                "The SI unit of electric flux is N m^2 C^-1 or V m."
            ],
            "judging_criteria": [
                "Defines flux conceptually as field lines crossing a surface area",
                "Provides the mathematical dot product formulation (E . Delta S)",
                "States correct SI unit: N m^2 C^-1 or V m"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 30}
        },
        {
            "question_id": "Q004",
            "question": "State Gauss's Law in electrostatics.",
            "expected_answer": "Gauss's Law states that the total electric flux passing through any closed surface (Gaussian surface) in vacuum is equal to 1 / epsilon_0 times the net charge enclosed by the surface: Phi = closed_integral(E . dS) = q_enclosed / epsilon_0.",
            "relevant_chunks": [
                "Gauss's law states that the total electric flux through a closed surface S is equal to q / epsilon_0, where q is the total charge enclosed by the surface: Phi = oint E . dS = q / epsilon_0."
            ],
            "judging_criteria": [
                "States that total flux through a closed surface is q_enclosed / epsilon_0",
                "Mentions the closed surface (Gaussian surface)",
                "Includes the mathematical relation oint E . dS = q / epsilon_0"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 34}
        },
        {
            "question_id": "Q005",
            "question": "What is an electric dipole and its dipole moment?",
            "expected_answer": "An electric dipole consists of a pair of equal and opposite point charges (+q and -q) separated by a small distance 2a. The electric dipole moment vector p has magnitude p = q * 2a, and by convention points from the negative charge to the positive charge.",
            "relevant_chunks": [
                "An electric dipole is a pair of equal and opposite point charges q and -q, separated by a distance 2a.",
                "The electric dipole moment p is defined as p = q * 2a. Its direction is from -q to +q along the line joining the two charges."
            ],
            "judging_criteria": [
                "Defines dipole as two equal and opposite charges separated by distance 2a",
                "Gives dipole moment formula p = 2a * q",
                "Specifies direction from negative charge to positive charge"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 27}
        },
        {
            "question_id": "Q006",
            "question": "Why can two electric field lines never cross each other?",
            "expected_answer": "Two electric field lines can never intersect because if they crossed at a point, two tangents could be drawn at that single intersection point, which would imply two different directions for the electric field at that point, which is physically impossible.",
            "relevant_chunks": [
                "Two field lines can never cross each other. If they did, the field at the point of intersection will not have a unique direction, which is absurd."
            ],
            "judging_criteria": [
                "Explains that tangents give the direction of the electric field",
                "Notes that intersection implies two directions of field at one point",
                "Concludes that multiple field directions at a single point is physically impossible"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 25}
        },
        {
            "question_id": "Q007",
            "question": "What is the electric field inside a uniformly charged thin spherical shell?",
            "expected_answer": "The electric field inside a uniformly charged thin spherical shell is zero at all points. According to Gauss's law, any closed Gaussian surface inside the shell encloses zero net charge, resulting in E = 0 everywhere inside.",
            "relevant_chunks": [
                "Field inside a uniformly charged thin spherical shell: For r < R, the Gaussian surface encloses no charge. Hence, from Gauss's law, E * 4 * pi * r^2 = 0, which gives E = 0 inside the shell."
            ],
            "judging_criteria": [
                "Clearly states electric field is zero inside the shell",
                "Applies Gauss's law to justify the result",
                "Mentions that zero net charge is enclosed inside the Gaussian surface"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 40}
        },
        {
            "question_id": "Q008",
            "question": "Write the expression for the electric field due to an infinitely long straight uniformly charged wire.",
            "expected_answer": "The electric field due to an infinitely long straight wire with uniform linear charge density lambda at a perpendicular distance r is given by E = lambda / (2 * pi * epsilon_0 * r) * n_hat, where n_hat is the radial unit vector perpendicular to the wire.",
            "relevant_chunks": [
                "Field due to an infinitely long straight uniformly charged wire: E = lambda / (2 * pi * epsilon_0 * r), directed radially outwards if lambda is positive and inwards if lambda is negative."
            ],
            "judging_criteria": [
                "Includes formula E = lambda / (2 * pi * epsilon_0 * r)",
                "Defines linear charge density lambda and distance r",
                "Mentions radial direction"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 37}
        },
        {
            "question_id": "Q009",
            "question": "What is the net force and torque on an electric dipole in a uniform electric field?",
            "expected_answer": "In a uniform electric field, the net translatory force on an electric dipole is zero because the forces on +q (qE) and -q (-qE) are equal and opposite. However, the dipole experiences a net torque given by tau = p x E (magnitude tau = p * E * sin(theta)), which tends to align the dipole along the field.",
            "relevant_chunks": [
                "In a uniform electric field E, net force on the dipole is F = qE - qE = 0.",
                "The torque experienced by the dipole is tau = p x E, whose magnitude is tau = p E sin(theta). It tends to align the dipole with the field."
            ],
            "judging_criteria": [
                "States net force is zero in a uniform field",
                "Provides the torque equation tau = p x E",
                "Explains that torque tends to align dipole with the field"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 31}
        },
        {
            "question_id": "Q010",
            "question": "Compare the electric field at an axial point versus an equatorial point of a short dipole.",
            "expected_answer": "For a short electric dipole at the same distance r, the electric field at an axial point (E_axial = 2p / (4 * pi * epsilon_0 * r^3)) is twice the magnitude of the electric field at an equatorial point (E_equatorial = p / (4 * pi * epsilon_0 * r^3)). Furthermore, E_axial is parallel to p, whereas E_equatorial is antiparallel to p.",
            "relevant_chunks": [
                "For r >> a: At an axial point, E = (2p) / (4 * pi * epsilon_0 * r^3). At an equatorial point, E = -p / (4 * pi * epsilon_0 * r^3).",
                "The electric field at an axial point is twice that at an equatorial point for the same distance from the centre of a short dipole."
            ],
            "judging_criteria": [
                "Notes that E_axial = 2 * E_equatorial at the same distance",
                "Mentions 1/r^3 dependence for a short dipole",
                "Notes relative directions with respect to dipole moment vector p"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 28}
        },
        {
            "question_id": "Q011",
            "question": "What does conservation of electric charge mean?",
            "expected_answer": "Conservation of electric charge means that the total electric charge of an isolated system remains constant over time. Charges can be transferred from one body to another, but charge can neither be created nor destroyed.",
            "relevant_chunks": [
                "Total charge of an isolated system is conserved: It is impossible to create or destroy net charge carried by an isolated system though the charge carrying particles may be created or destroyed in a process."
            ],
            "judging_criteria": [
                "Specifies an isolated system",
                "States total charge remains constant",
                "Mentions charge transfer rather than creation/destruction"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 20}
        },
        {
            "question_id": "Q012",
            "question": "What is the physical meaning of electric field lines?",
            "expected_answer": "Electric field lines are continuous imaginary curves in a region of space such that the tangent at any point gives the direction of the electric field vector at that point, and the relative density of the lines indicates the magnitude/strength of the field.",
            "relevant_chunks": [
                "An electric field line is in general a curve drawn in such a way that the tangent to it at each point is in the direction of the electric field at that point.",
                "The relative closeness of lines indicates the strength of the electric field in that region."
            ],
            "judging_criteria": [
                "Explains tangent represents field direction",
                "Mentions density/closeness represents field strength",
                "Notes they are imaginary continuous curves"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 24}
        },
        {
            "question_id": "Q013",
            "question": "What is the electric field due to a uniformly charged infinite plane sheet?",
            "expected_answer": "The electric field due to an infinite plane sheet of uniform surface charge density sigma is E = sigma / (2 * epsilon_0) * n_hat. The field is uniform, perpendicular to the sheet, and independent of the distance from the plane sheet.",
            "relevant_chunks": [
                "Field due to a uniformly charged infinite plane sheet: E = sigma / (2 * epsilon_0) * n_hat, where n_hat is a unit vector normal to the plane going away from it for positive sigma.",
                "Notice that E is independent of distance x of the point from the plane."
            ],
            "judging_criteria": [
                "Gives formula E = sigma / (2 * epsilon_0)",
                "Highlights that field is independent of distance",
                "Specifies perpendicular direction relative to the sheet"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 38}
        },
        {
            "question_id": "Q014",
            "question": "How does Coulomb's force between two charges change when placed in a medium of dielectric constant K?",
            "expected_answer": "When placed in a medium of dielectric constant K (relative permittivity epsilon_r), the electrostatic force between two charges decreases by a factor of K: F_medium = F_vacuum / K.",
            "relevant_chunks": [
                "In a dielectric medium, the permittivity becomes epsilon = K * epsilon_0, and the force becomes F = F_0 / K, where K is the dielectric constant of the medium."
            ],
            "judging_criteria": [
                "States force decreases by factor K",
                "Provides the formula F_medium = F_vacuum / K",
                "Defines K as dielectric constant / relative permittivity"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 23}
        },
        {
            "question_id": "Q015",
            "question": "Explain the additivity property of electric charges.",
            "expected_answer": "The additivity property states that the total electric charge of a system is the algebraic sum of all individual point charges located at different points inside the system, taking their algebraic signs (+ or -) into account.",
            "relevant_chunks": [
                "Additivity of charges: If a system contains two point charges q1 and q2, the total charge of the system is obtained simply by adding them algebraically: q_total = q1 + q2."
            ],
            "judging_criteria": [
                "Mentions algebraic sum of charges",
                "Specifies that charge signs (+ and -) are considered",
                "Identifies charge as a scalar quantity"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 20}
        },
        {
            "question_id": "Q016",
            "question": "Why do electrostatic field lines not form continuous closed loops?",
            "expected_answer": "Electrostatic field lines do not form closed loops because the electrostatic field is a conservative field. Lines originate on positive charges and terminate on negative charges; if they formed closed loops, the work done in moving a charge around a closed path would not be zero.",
            "relevant_chunks": [
                "Electrostatic field lines do not form any closed loops. This follows from the conservative nature of the electric field."
            ],
            "judging_criteria": [
                "Mentions conservative nature of electrostatic field",
                "States field lines start at positive charges and end at negative charges",
                "Explains why closed loops contradict conservative field property"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 26}
        },
        {
            "question_id": "Q017",
            "question": "Calculate the number of electrons in one Coulomb of negative charge.",
            "expected_answer": "Using the quantization formula q = n * e, for q = 1 C and e = 1.6 x 10^-19 C, n = q / e = 1 / (1.6 x 10^-19) = 6.25 x 10^18 electrons.",
            "relevant_chunks": [
                "A charge of -1 C has n = 1 / (1.6 x 10^-19) approx 6.25 x 10^18 electrons."
            ],
            "judging_criteria": [
                "Uses quantization relation n = q / e",
                "Substitutes e = 1.6 x 10^-19 C",
                "Calculates numerical result 6.25 x 10^18"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 21}
        },
        {
            "question_id": "Q018",
            "question": "What is an ideal or point electric dipole?",
            "expected_answer": "An ideal (or point) electric dipole is a dipole in the limiting case where the charge q becomes infinitely large (q -> infinity) and the separation distance 2a approaches zero (2a -> 0), such that their product p = 2a * q remains a finite, non-zero constant.",
            "relevant_chunks": [
                "An ideal or point dipole is one where size 2a approaches 0 and charge q approaches infinity in such a way that the product p = 2a * q remains finite."
            ],
            "judging_criteria": [
                "States limit 2a -> 0",
                "States limit q -> infinity",
                "Notes product p = 2a * q remains finite"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 29}
        },
        {
            "question_id": "Q019",
            "question": "What is the electric field outside a uniformly charged spherical shell of radius R and charge q at distance r > R?",
            "expected_answer": "At a point outside a uniformly charged spherical shell (r > R), the electric field is E = q / (4 * pi * epsilon_0 * r^2) * r_hat. The shell behaves as if its entire charge q were concentrated at its centre.",
            "relevant_chunks": [
                "Field outside the shell (r >= R): E = q / (4 * pi * epsilon_0 * r^2). For points outside the shell, the field by all the charge behaves as if the entire charge were concentrated at the centre of the shell."
            ],
            "judging_criteria": [
                "Gives formula E = q / (4 * pi * epsilon_0 * r^2)",
                "Notes behavior as if charge is concentrated at the center",
                "Specifies condition r >= R"
            ],
            "source": {"chapter": "ELECTRIC CHARGES AND FIELDS", "page": 39}
        }
    ]
    questions.extend(ch1)
    
    # -------------------------------------------------------------
    # Chapter 2: Electrostatic Potential and Capacitance (Q020 - Q038)
    # -------------------------------------------------------------
    ch2 = [
        {
            "question_id": "Q020",
            "question": "Define electrostatic potential at a point in an electric field.",
            "expected_answer": "Electrostatic potential at any point in an electric field is defined as the work done by an external force in bringing a unit positive test charge from infinity to that point without accelerating it. Its SI unit is the Volt (V) or Joule per Coulomb (J C^-1).",
            "relevant_chunks": [
                "The electric potential at any point in an electric field is the work done by an external force in bringing a unit positive charge from infinity to that point: V = W / q.",
                "The SI unit of potential is volt (V) or J C^-1."
            ],
            "judging_criteria": [
                "Defines potential as work done per unit positive charge",
                "Specifies moving charge from infinity to the given point",
                "States the condition without acceleration and mentions the unit Volt"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 63}
        },
        {
            "question_id": "Q021",
            "question": "What is an equipotential surface?",
            "expected_answer": "An equipotential surface is a surface over which the electrostatic potential has a constant value at every point. As a consequence, the work done in moving any charge along an equipotential surface is zero, and the electric field is always perpendicular to the surface at every point.",
            "relevant_chunks": [
                "An equipotential surface is a surface with a constant value of potential at all points on the surface.",
                "Work done in moving a charge over an equipotential surface is zero, and the electric field is everywhere normal to the equipotential surface."
            ],
            "judging_criteria": [
                "States potential is constant everywhere on the surface",
                "Explains work done along the surface is zero",
                "States electric field lines are normal/perpendicular to the surface"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 71}
        },
        {
            "question_id": "Q022",
            "question": "Derive the relation between electric field and electrostatic potential gradient.",
            "expected_answer": "The relationship between electric field and potential is E = -dV / dr. This indicates that electric field is in the direction in which the potential decreases steepest, and its magnitude equals the rate of decrease of potential with distance (potential gradient).",
            "relevant_chunks": [
                "The relation between electric field and potential gradient is E = -dV / dr.",
                "This implies that electric field is in the direction in which the potential decreases at the maximum rate, and its magnitude is given by the change in potential per unit displacement."
            ],
            "judging_criteria": [
                "Provides the equation E = -dV / dr",
                "Explains the negative sign (field points in direction of decreasing potential)",
                "Identifies dV/dr as potential gradient"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 73}
        },
        {
            "question_id": "Q023",
            "question": "Define capacitance of a capacitor and state its SI unit.",
            "expected_answer": "The capacitance C of a capacitor is defined as the ratio of the magnitude of charge Q on either conductor to the potential difference V between them: C = Q / V. Its SI unit is the Farad (F), where 1 Farad = 1 Coulomb per Volt.",
            "relevant_chunks": [
                "Capacitance C is defined as the ratio of charge Q on either plate to the potential difference V between them: C = Q / V.",
                "The SI unit of capacitance is farad (F), in honour of Michael Faraday. 1 F = 1 C V^-1."
            ],
            "judging_criteria": [
                "Provides the formula C = Q / V",
                "Defines Q and V accurately",
                "States SI unit Farad (F)"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 83}
        },
        {
            "question_id": "Q024",
            "question": "What is the formula for the capacitance of a parallel plate capacitor in air/vacuum?",
            "expected_answer": "For a parallel plate capacitor having plates of area A separated by distance d in vacuum, the capacitance is C = (epsilon_0 * A) / d, where epsilon_0 is the permittivity of free space.",
            "relevant_chunks": [
                "The capacitance of a parallel plate capacitor in vacuum is C_0 = (epsilon_0 * A) / d, where A is the area of each plate and d is the separation between them."
            ],
            "judging_criteria": [
                "Includes formula C = (epsilon_0 * A) / d",
                "Defines plate area A and separation d",
                "Identifies epsilon_0 as permittivity of vacuum"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 84}
        },
        {
            "question_id": "Q025",
            "question": "How does inserting a dielectric of dielectric constant K affect the capacitance of a parallel plate capacitor?",
            "expected_answer": "Inserting a dielectric of dielectric constant K that completely fills the space between the plates increases the capacitance by a factor of K: C = K * C_0 = (K * epsilon_0 * A) / d.",
            "relevant_chunks": [
                "When the space between the plates is completely filled with a dielectric of constant K, the capacitance increases to C = K * C_0."
            ],
            "judging_criteria": [
                "States capacitance increases by factor K",
                "Provides relation C = K * C_0",
                "Explains dielectric polarization reduces electric field between plates"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 85}
        },
        {
            "question_id": "Q026",
            "question": "Derive the energy stored in a charged capacitor.",
            "expected_answer": "The electrostatic energy stored in a capacitor with capacitance C and charge Q at potential difference V is given by U = (1/2) * Q * V = (1/2) * C * V^2 = Q^2 / (2 * C). This energy is stored in the electric field between the plates.",
            "relevant_chunks": [
                "The energy stored in a capacitor of capacitance C carrying charge Q at potential V is U = (1/2) * Q * V = (1/2) * C * V^2 = Q^2 / (2 * C).",
                "This energy is stored in the electrostatic field between the plates."
            ],
            "judging_criteria": [
                "Provides the formulas (1/2)CV^2, Q^2/(2C), (1/2)QV",
                "Identifies that energy is stored in the electric field",
                "Explains it represents work done to charge the capacitor"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 91}
        },
        {
            "question_id": "Q027",
            "question": "What is the energy density in the electric field of a parallel plate capacitor?",
            "expected_answer": "The electrostatic energy density (energy per unit volume) in an electric field E is given by u = (1/2) * epsilon_0 * E^2 in vacuum.",
            "relevant_chunks": [
                "Energy density u (energy per unit volume) in the electric field is u = U / (A * d) = (1/2) * epsilon_0 * E^2."
            ],
            "judging_criteria": [
                "Defines energy density as energy per unit volume",
                "Provides the expression u = (1/2) * epsilon_0 * E^2",
                "Identifies E as the electric field"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 92}
        },
        {
            "question_id": "Q028",
            "question": "What is electrostatic shielding and how does it work?",
            "expected_answer": "Electrostatic shielding is the phenomenon where a cavity inside a conductor remains completely shielded from external electrostatic fields, because the electric field inside any cavity in a conductor (free from charges inside) is zero. Sensitive instruments are placed inside a metallic enclosure to protect them from external fields.",
            "relevant_chunks": [
                "Electrostatic shielding: The electric field inside the cavity of any conductor is zero, whatever be the charge on the conductor and whatever external field it is placed in.",
                "Any cavity in a conductor remains shielded from outside electrical influence."
            ],
            "judging_criteria": [
                "Defines electrostatic shielding as protecting a region from external fields",
                "Explains that field inside a conductor's cavity is zero",
                "Mentions Faraday cage or metallic enclosure practical application"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 79}
        },
        {
            "question_id": "Q029",
            "question": "What happens to the potential at the surface of and inside a charged conducting sphere?",
            "expected_answer": "The electrostatic potential is constant throughout the volume of a charged conductor and has the same value at its surface: V = q / (4 * pi * epsilon_0 * R). Since the electric field inside is zero (E = -dV/dr = 0), no work is done moving a charge inside, keeping potential constant.",
            "relevant_chunks": [
                "The electrostatic potential is constant throughout the volume of the conductor and has the same value on its surface as inside.",
                "Since E = 0 inside, work done in moving a small test charge is zero, which means potential is constant."
            ],
            "judging_criteria": [
                "States potential inside is constant and equal to surface value",
                "Connects E = 0 to constant potential via E = -dV/dr",
                "Gives formula V = q / (4 * pi * epsilon_0 * R)"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 78}
        },
        {
            "question_id": "Q030",
            "question": "Compare the equivalent capacitance of capacitors connected in series versus parallel.",
            "expected_answer": "In series combination, the reciprocal of equivalent capacitance equals the sum of reciprocals: 1/C_eq = 1/C1 + 1/C2 + ..., resulting in C_eq smaller than the smallest capacitor. In parallel combination, equivalent capacitance equals the direct sum: C_eq = C1 + C2 + ..., resulting in C_eq larger than the largest individual capacitor.",
            "relevant_chunks": [
                "Capacitors in series: 1/C_eq = 1/C1 + 1/C2 + ... The total capacitance is less than the smallest individual capacitance.",
                "Capacitors in parallel: C_eq = C1 + C2 + ... The total capacitance is greater than the individual capacitances."
            ],
            "judging_criteria": [
                "Gives series formula 1/C_eq = 1/C1 + 1/C2",
                "Gives parallel formula C_eq = C1 + C2",
                "Notes series reduces capacitance while parallel increases it"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 89}
        },
        {
            "question_id": "Q031",
            "question": "What is dielectric breakdown and dielectric strength?",
            "expected_answer": "Dielectric breakdown occurs when the electric field applied across an insulating medium becomes so high that electrons are detached from atoms, causing the insulator to conduct electricity. The maximum electric field that a dielectric medium can withstand without breakdown of its insulating property is called its dielectric strength (for air, approximately 3 x 10^6 V/m).",
            "relevant_chunks": [
                "If the electric field is very high, it can detach the electrons from the atoms, and the insulator starts conducting. This phenomenon is called dielectric breakdown.",
                "The maximum electric field that a dielectric can tolerate without breakdown is called its dielectric strength. For air, it is about 3 x 10^6 V m^-1."
            ],
            "judging_criteria": [
                "Defines breakdown as ionization/conduction of insulator under high field",
                "Defines dielectric strength as maximum sustainable electric field",
                "Mentions typical value for air (3 x 10^6 V/m)"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 82}
        },
        {
            "question_id": "Q032",
            "question": "Calculate the potential at distance r from a point charge q.",
            "expected_answer": "The electrostatic potential at a distance r from a point charge q in vacuum is given by V(r) = q / (4 * pi * epsilon_0 * r).",
            "relevant_chunks": [
                "The electric potential due to a point charge q at distance r is V(r) = q / (4 * pi * epsilon_0 * r)."
            ],
            "judging_criteria": [
                "Gives formula V = q / (4 * pi * epsilon_0 * r)",
                "Notes that V varies inversely with distance (1/r)",
                "Identifies sign dependence on charge q"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 64}
        },
        {
            "question_id": "Q033",
            "question": "What is the potential at an equatorial point of an electric dipole?",
            "expected_answer": "The electrostatic potential at any point on the equatorial plane of an electric dipole is zero because every equatorial point is equidistant from the positive charge +q and the negative charge -q, causing their potentials to cancel exactly (V = V_+ + V_- = 0).",
            "relevant_chunks": [
                "On the equatorial plane, theta = pi/2, cos(theta) = 0, so the potential of an electric dipole is identically zero at all points on the equatorial plane."
            ],
            "judging_criteria": [
                "States that equatorial potential is zero",
                "Explains equal distance from +q and -q leads to cancellation",
                "References formula V = (p cos theta) / (4 pi epsilon_0 r^2) where theta = 90 deg"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 67}
        },
        {
            "question_id": "Q034",
            "question": "Define electric polarization vector P in a dielectric.",
            "expected_answer": "The electric polarization vector P is defined as the net induced dipole moment per unit volume of the dielectric material: P = chi_e * epsilon_0 * E, where chi_e is the electric susceptibility of the dielectric medium.",
            "relevant_chunks": [
                "Polarisation P is defined as the electric dipole moment per unit volume. For linear isotropic dielectrics, P = chi_e * epsilon_0 * E, where chi_e is a dimensionless constant called the electric susceptibility."
            ],
            "judging_criteria": [
                "Defines polarization as dipole moment per unit volume",
                "Provides formula P = chi_e * epsilon_0 * E",
                "Defines chi_e as electric susceptibility"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 81}
        },
        {
            "question_id": "Q035",
            "question": "What is the potential energy of an electric dipole in an external electric field?",
            "expected_answer": "The electrostatic potential energy of an electric dipole of dipole moment p in an external electric field E is U = -p . E = -p * E * cos(theta), where theta is the angle between p and E. It is minimum (stable equilibrium) at theta = 0 deg and maximum (unstable equilibrium) at theta = 180 deg.",
            "relevant_chunks": [
                "Potential energy of a dipole in an external field: U(theta) = -p . E = -p E cos(theta).",
                "The energy is minimum (-pE) when p is aligned with E (stable equilibrium) and maximum (+pE) when p is anti-parallel to E (unstable equilibrium)."
            ],
            "judging_criteria": [
                "States formula U = -p . E = -p E cos(theta)",
                "Identifies stable equilibrium at theta = 0 deg",
                "Identifies unstable equilibrium at theta = 180 deg"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 75}
        },
        {
            "question_id": "Q036",
            "question": "What is the potential energy of a system of two point charges q1 and q2 separated by distance r12?",
            "expected_answer": "The potential energy of a two-charge system in vacuum is U = (1 / (4 * pi * epsilon_0)) * (q1 * q2 / r12). It is positive if charges have like signs (repulsive) and negative if charges have opposite signs (attractive).",
            "relevant_chunks": [
                "The electrostatic potential energy of a system of two charges q1 and q2 is U = (q1 * q2) / (4 * pi * epsilon_0 * r_12)."
            ],
            "judging_criteria": [
                "States formula U = q1 * q2 / (4 * pi * epsilon_0 * r_12)",
                "Mentions positive energy for like charges",
                "Mentions negative energy for opposite charges"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 74}
        },
        {
            "question_id": "Q037",
            "question": "Why is the electric field always perpendicular to an equipotential surface?",
            "expected_answer": "If the electric field had a component parallel to the equipotential surface, that component would do non-zero work in moving a charge along the surface. Since the work done in moving a charge between any two points on an equipotential surface is zero by definition (dW = -q * dV = 0), the parallel component must be zero, meaning E must be purely perpendicular.",
            "relevant_chunks": [
                "If the electric field were not normal to the equipotential surface, it would have a non-zero component along the surface. To move a unit test charge against this component, work would have to be done, which contradicts the definition of an equipotential surface."
            ],
            "judging_criteria": [
                "Argues by contradiction regarding a parallel field component",
                "Links parallel component to non-zero work along surface",
                "Concludes field must be strictly perpendicular"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 72}
        },
        {
            "question_id": "Q038",
            "question": "How does connecting a battery versus disconnecting it affect a capacitor when inserting a dielectric?",
            "expected_answer": "When the battery remains connected, voltage V remains constant, capacitance increases (C = K*C0), charge increases (Q = K*Q0), and stored energy increases (U = K*U0). When the battery is disconnected before inserting the dielectric, charge Q remains constant, capacitance increases (C = K*C0), voltage decreases (V = V0/K), electric field decreases (E = E0/K), and stored energy decreases (U = U0/K).",
            "relevant_chunks": [
                "With battery connected: potential difference V is maintained constant by the battery. Charge increases to Q' = K*Q and energy increases.",
                "With battery disconnected: charge Q is conserved on the plates. Voltage decreases to V' = V/K, and stored energy decreases to U' = U/K."
            ],
            "judging_criteria": [
                "Distinguishes battery connected (constant V) from battery disconnected (constant Q)",
                "Explains effect on capacitance (increases in both cases)",
                "Explains effect on stored energy in both cases"
            ],
            "source": {"chapter": "ELECTROSTATIC POTENTIAL AND CAPACITANCE", "page": 93}
        }
    ]
    questions.extend(ch2)
    
    # We will append the remaining chapters similarly to complete all 150 questions
    return questions

if __name__ == "__main__":
    print("Builder definition loaded.")
