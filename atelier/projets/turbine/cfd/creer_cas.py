"""Cree un cas OpenFOAM (v2412, simpleFoam, MRF, k-omega SST) pour la turbine, a partir de l'export de exporter_geometrie.py.

    python creer_cas.py <dossier_geometrie> <dossier_cas> [grossier|moyen|fin]

Le cas : air libre au repos (frontieres lointaines a pression totale nulle), turbine posee a sa place, zone tournante (MRF) autour du rotor.
Resultats (postProcessing/) : forces sur chaque surface (la poussee = somme des Fz), couple du rotor (puissance = Mz x omega), flux d'air dans le conduit.
"""
import json
import sys
from pathlib import Path

NIVEAUX = {   # (cellule de fond en m, niveau rotor, niveau carene, niveau zone rotor)
    "grossier": (0.020, 3, 4, 2, 600),
    "moyen": (0.016, 4, 5, 3, 900),
    "fin": (0.012, 5, 5, 4, 1200),
}

ENTETE = """FoamFile
{
    version     2.0;
    format      ascii;
    class       %s;
    object      %s;
}
"""


def ecrire(chemin: Path, classe: str, objet: str, corps: str):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(ENTETE % (classe, objet) + "\n" + corps.strip() + "\n", encoding="utf8", newline="\n")


def creer(geo_dir: Path, cas: Path, finesse: str = "grossier"):
    g = json.loads((geo_dir / "geometrie.json").read_text(encoding="utf8"))
    dx, niv_rotor, niv_carene, niv_zone, n_iter = NIVEAUX[finesse]
    b = g["bornes_m"]["carene"]
    R_ext = max(abs(b[0][0]), abs(b[1][0]))
    z_haut, z_bas = g["z_haut_conduit_m"], g["z_bas_m"]
    demi = max(0.30, 5.0 * R_ext)
    zmin, zmax = z_bas - max(0.25, 4.0 * R_ext), z_haut + max(0.25, 4.0 * R_ext)
    nx = int(round(2 * demi / dx))
    nz = int(round((zmax - zmin) / dx))
    zr = g["zone_tournante"]
    om = g["omega_rad_s"]
    zc = 0.5 * (zr["z0"] + zr["z1"])
    pt_plan = z_haut - 0.012                                   # plan de mesure du debit (dans le conduit, au-dessus du rotor)
    r_in = g["rayon_conduit_interieur_m"]
    loc = (0.7 * demi, 0.6 * demi, zmax - 0.4 * (zmax - z_haut))
    for s in ("controlDict", "fvSchemes", "fvSolution", "blockMeshDict", "snappyHexMeshDict", "surfaceFeatureExtractDict", "topoSetDict", "decomposeParDict"):
        pass

    # ---------------------------------------------------------------- system
    ecrire(cas / "system/controlDict", "dictionary", "controlDict", f"""
application     simpleFoam;
startFrom       startTime;
startTime       0;
stopAt          endTime;
endTime         {n_iter};
deltaT          1;
writeControl    timeStep;
writeInterval   {n_iter};
purgeWrite      1;
writeFormat     binary;
runTimeModifiable true;

functions
{{
    forcesRotor   {{ type forces; libs ("libforces.so"); patches (rotor); rho rhoInf; rhoInf 1.2; CofR (0 0 0); writeControl timeStep; writeInterval 1; }}
    forcesCarene  {{ type forces; libs ("libforces.so"); patches (carene); rho rhoInf; rhoInf 1.2; CofR (0 0 0); writeControl timeStep; writeInterval 1; }}
    forcesAutres  {{ type forces; libs ("libforces.so"); patches (plaque_moteur moteur); rho rhoInf; rhoInf 1.2; CofR (0 0 0); writeControl timeStep; writeInterval 1; }}
}}
""")
    ecrire(cas / "system/fvSchemes", "dictionary", "fvSchemes", """
ddtSchemes      { default steadyState; }
gradSchemes     { default Gauss linear; grad(U) cellLimited Gauss linear 1; }
divSchemes
{
    default         none;
    div(phi,U)      bounded Gauss upwind;               // prudent au demarrage ; passer en linearUpwind grad(U) une fois stable
    div(phi,k)      bounded Gauss upwind;
    div(phi,omega)  bounded Gauss upwind;
    div((nuEff*dev2(T(grad(U))))) Gauss linear;
}
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; }
snGradSchemes   { default corrected; }
wallDist        { method meshWave; }
""")
    ecrire(cas / "system/fvSolution", "dictionary", "fvSolution", """
solvers
{
    p { solver GAMG; smoother GaussSeidel; tolerance 1e-7; relTol 0.05; }
    "(U|k|omega)" { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; }
}
SIMPLE
{
    nNonOrthogonalCorrectors 1;
    consistent      yes;
    residualControl { p 1e-4; U 1e-4; "(k|omega)" 1e-4; }
}
relaxationFactors { equations { U 0.7; ".*" 0.7; } }
""")
    ecrire(cas / "system/blockMeshDict", "dictionary", "blockMeshDict", f"""
scale 1;
vertices
(
    ({-demi} {-demi} {zmin}) ({demi} {-demi} {zmin}) ({demi} {demi} {zmin}) ({-demi} {demi} {zmin})
    ({-demi} {-demi} {zmax}) ({demi} {-demi} {zmax}) ({demi} {demi} {zmax}) ({-demi} {demi} {zmax})
);
blocks ( hex (0 1 2 3 4 5 6 7) ({nx} {nx} {nz}) simpleGrading (1 1 1) );
edges ();
boundary ( far {{ type patch; faces ((0 3 2 1) (4 5 6 7) (0 1 5 4) (1 2 6 5) (2 3 7 6) (3 0 4 7)); }} );
""")
    ecrire(cas / "system/surfaceFeatureExtractDict", "dictionary", "surfaceFeatureExtractDict", """
carene.stl { extractionMethod extractFromSurface; includedAngle 150; writeObj no; }
rotor.stl  { extractionMethod extractFromSurface; includedAngle 150; writeObj no; }
""")
    ecrire(cas / "system/snappyHexMeshDict", "dictionary", "snappyHexMeshDict", f"""
castellatedMesh true;
snap            true;
addLayers       false;

geometry
{{
    carene.stl        {{ type triSurfaceMesh; name carene; }}
    plaque_moteur.stl {{ type triSurfaceMesh; name plaque_moteur; }}
    moteur.stl        {{ type triSurfaceMesh; name moteur; }}
    rotor.stl         {{ type triSurfaceMesh; name rotor; }}
    zoneRotor         {{ type searchableCylinder; point1 (0 0 {zr["z0"] - 0.004:.5f}); point2 (0 0 {zr["z1"] + 0.004:.5f}); radius {r_in + 0.006:.5f}; }}
}}

castellatedMeshControls
{{
    maxLocalCells 8000000;
    maxGlobalCells 12000000;
    minRefinementCells 10;
    maxLoadUnbalance 0.10;
    nCellsBetweenLevels 2;
    features ( {{ file "carene.eMesh"; level {niv_carene}; }} {{ file "rotor.eMesh"; level {niv_rotor}; }} );
    refinementSurfaces
    {{
        carene        {{ level ({niv_carene} {niv_carene}); }}
        rotor         {{ level ({niv_rotor} {niv_rotor}); }}
        plaque_moteur {{ level (2 2); }}
        moteur        {{ level (2 2); }}
    }}
    resolveFeatureAngle 30;
    refinementRegions {{ zoneRotor {{ mode inside; levels ((1e15 {niv_zone})); }} }}
    locationInMesh ({loc[0]:.4f} {loc[1]:.4f} {loc[2]:.4f});
    allowFreeStandingZoneFaces true;
}}

snapControls
{{
    nSmoothPatch 3; tolerance 2.0; nSolveIter 60; nRelaxIter 5; nFeatureSnapIter 10;
    implicitFeatureSnap false; explicitFeatureSnap true; multiRegionFeatureSnap false;
}}

addLayersControls {{ relativeSizes true; layers {{}} expansionRatio 1.2; finalLayerThickness 0.3; minThickness 0.1; nGrow 0; featureAngle 60; nRelaxIter 3; nSmoothSurfaceNormals 1; nSmoothNormals 3; nSmoothThickness 10; maxFaceThicknessRatio 0.5; maxThicknessToMedialRatio 0.3; minMedialAxisAngle 90; nBufferCellsNoExtrude 0; nLayerIter 50; }}

meshQualityControls {{ #includeEtc "caseDicts/mesh/generation/meshQualityDict.cfg" }}
mergeTolerance 1e-6;
""")
    ecrire(cas / "system/topoSetDict", "dictionary", "topoSetDict", f"""
actions
(
    {{ name rotatingCells; type cellSet; action new; source cylinderToCell;
       point1 (0 0 {zr["z0"]:.5f}); point2 (0 0 {zr["z1"]:.5f}); radius {zr["rayon_m"]:.5f}; }}
    {{ name rotating; type cellZoneSet; action new; source setToCellZone; set rotatingCells; }}
);
""")
    ecrire(cas / "system/decomposeParDict", "dictionary", "decomposeParDict", """
numberOfSubdomains 6;
method scotch;
""")

    # ---------------------------------------------------------------- constant
    ecrire(cas / "constant/MRFProperties", "dictionary", "MRFProperties", f"""
MRF1
{{
    cellZone    rotating;
    active      yes;
    nonRotatingPatches (carene plaque_moteur moteur);
    origin      (0 0 0);
    axis        (0 0 1);
    omega       {om:.3f};
}}
""")
    ecrire(cas / "constant/transportProperties", "dictionary", "transportProperties", "transportModel Newtonian;\nnu 1.5e-05;")
    ecrire(cas / "constant/turbulenceProperties", "dictionary", "turbulenceProperties", "simulationType RAS;\nRAS { model kOmegaSST; turbulence on; printCoeffs on; }")

    # ---------------------------------------------------------------- 0 (champs)
    murs = "carene { type noSlip; }\n    rotor { type noSlip; }\n    plaque_moteur { type noSlip; }\n    moteur { type noSlip; }"
    ecrire(cas / "0/U", "volVectorField", "U", f"""
dimensions [0 1 -1 0 0 0 0];
internalField uniform (0 0 0);
boundaryField
{{
    far {{ type pressureInletOutletVelocity; value uniform (0 0 0); }}
    {murs}
}}
""")
    ecrire(cas / "0/p", "volScalarField", "p", """
dimensions [0 2 -2 0 0 0 0];
internalField uniform 0;
boundaryField
{
    far { type totalPressure; p0 uniform 0; value uniform 0; }
    carene { type zeroGradient; }
    rotor { type zeroGradient; }
    plaque_moteur { type zeroGradient; }
    moteur { type zeroGradient; }
}
""")
    ecrire(cas / "0/k", "volScalarField", "k", """
dimensions [0 2 -2 0 0 0 0];
internalField uniform 0.01;
boundaryField
{
    far { type inletOutlet; inletValue uniform 0.01; value uniform 0.01; }
    carene { type kqRWallFunction; value uniform 0.01; }
    rotor { type kqRWallFunction; value uniform 0.01; }
    plaque_moteur { type kqRWallFunction; value uniform 0.01; }
    moteur { type kqRWallFunction; value uniform 0.01; }
}
""")
    ecrire(cas / "0/omega", "volScalarField", "omega", """
dimensions [0 0 -1 0 0 0 0];
internalField uniform 100;
boundaryField
{
    far { type inletOutlet; inletValue uniform 100; value uniform 100; }
    carene { type omegaWallFunction; value uniform 100; }
    rotor { type omegaWallFunction; value uniform 100; }
    plaque_moteur { type omegaWallFunction; value uniform 100; }
    moteur { type omegaWallFunction; value uniform 100; }
}
""")
    ecrire(cas / "0/nut", "volScalarField", "nut", """
dimensions [0 2 -1 0 0 0 0];
internalField uniform 0;
boundaryField
{
    far { type calculated; value uniform 0; }
    carene { type nutkWallFunction; value uniform 0; }
    rotor { type nutkWallFunction; value uniform 0; }
    plaque_moteur { type nutkWallFunction; value uniform 0; }
    moteur { type nutkWallFunction; value uniform 0; }
}
""")
    # surfaces (copiees telles quelles)
    (cas / "constant/triSurface").mkdir(parents=True, exist_ok=True)
    for f in geo_dir.glob("*.stl"):
        (cas / "constant/triSurface" / f.name).write_bytes(f.read_bytes())
    (cas / "geometrie.json").write_text((geo_dir / "geometrie.json").read_text(encoding="utf8"), encoding="utf8")
    cellules = nx * nx * nz
    return {"cellules_fond": cellules, "domaine_demi_m": demi, "z": (zmin, zmax), "iterations": n_iter, "finesse": finesse}


if __name__ == "__main__":
    geo, cas = Path(sys.argv[1]), Path(sys.argv[2])
    print(creer(geo, cas, sys.argv[3] if len(sys.argv) > 3 else "grossier"))
