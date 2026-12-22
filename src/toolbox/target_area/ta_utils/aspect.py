import logging
from typing import Any, Optional, Union

import numpy as np
import shapely
import pandas as pd
import geopandas as gpd
from scipy.spatial import cKDTree
from sklearn.cluster import DBSCAN
from shapely.ops import voronoi_diagram
from shapely.geometry import Polygon, MultiPolygon, MultiPoint, box

from toolbox.configs import CONFIG
from toolbox.access import ReadDBData

CLUSTER_EPS_METERS: float = 45.0      # Core distance between buildings to form a built-up cluster
RURAL_CLUSTER_EPS_METERS: float = 85.0    # Clustering distance for rural settlements / hamlets
MIN_SAMPLES: int = 2              # Minimum building count to form a cluster
CLUSTER_EXPANSION_BUFFER_M: float = 15.0
SEARCH_RADIUS_M: float = 200.0    # Buildings this close to a settlement point are considered for its extent
METRES_PER_DEGREE: float = 108_000.0   # a degree of longitude at Nigeria's northern edge (~14 N), rounded down

def cluster_building_footprints(buildings_gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """
    Clusters building centroids using spatial DBSCAN.
    Buildings within eps_meters distance form contiguous settlement clusters.
    """
    logging.info(f"Running DBSCAN clustering with eps={CLUSTER_EPS_METERS}m, min_samples={MIN_SAMPLES}...")

    # Extract building centroids for efficient spatial clustering
    centroids = buildings_gdf.geometry.centroid
    coords = np.vstack([centroids.x.values, centroids.y.values]).T

    # One core: this runs inside the shared server, next to other people's jobs.
    db = DBSCAN(eps=CLUSTER_EPS_METERS, min_samples=MIN_SAMPLES, metric="euclidean")
    cluster_labels = db.fit_predict(coords)

    buildings_gdf["cluster_id"] = cluster_labels

    # For noise points (cluster_id == -1), assign individual unique cluster IDs
    noise_mask = buildings_gdf["cluster_id"] == -1
    noise_count = noise_mask.sum()
    if noise_count > 0:
        max_cluster = cluster_labels.max()
        buildings_gdf.loc[noise_mask, "cluster_id"] = range(max_cluster + 1, max_cluster + 1 + noise_count)

    num_clusters = buildings_gdf["cluster_id"].nunique()
    logging.info(f"Generated {num_clusters:,} distinct morphological building clusters.")
    return buildings_gdf


def generate_cluster_extents(clustered_buildings: gpd.GeoDataFrame, expansion_buffer_m: float) -> gpd.GeoDataFrame:
    """
    Creates a unified settlement extent polygon per cluster by buffering individual
    building footprints and taking their union.
    """
    logging.info("Dissolving building clusters into settlement extents...")

    # Buffer each building outward to connect nearby compound structures
    buffered = clustered_buildings.copy()
    buffered["geometry"] = buffered.geometry.buffer(expansion_buffer_m)

    # Add explicit building_count column (each row is 1 building)
    buffered["building_count"] = 1

    # Dissolve by cluster_id
    cluster_extents = buffered[["cluster_id", "building_area_sqm", "building_count", "geometry"]].dissolve(by="cluster_id", aggfunc={
        "building_area_sqm": "sum",
        "building_count": "sum"
    }).reset_index()

    cluster_extents["extent_area_sqm"] = cluster_extents.geometry.area

    logging.info(f"Generated {len(cluster_extents):,} contiguous cluster extents.")
    return cluster_extents


def partition_multi_mlos_cluster(
        cluster_geom: Union[Polygon, MultiPolygon],
        mlos_subset: gpd.GeoDataFrame,
        unique_col: str
) -> list[dict]:
    """
    Partitions a single contiguous cluster polygon among multiple MLoS points
    using constrained Voronoi tessellation, guaranteeing ZERO BOUNDARY OVERLAP.
    """
    if len(mlos_subset) == 1:
        return [{unique_col: mlos_subset.iloc[0][unique_col], "geometry": cluster_geom}]

    # Deduplicate MLoS coordinates in case identical coordinates exist
    unique_points = mlos_subset.drop_duplicates(subset=["geometry"]).copy()
    if len(unique_points) < 2:
        # If coordinates are identical, assign the whole extent to the first settlement
        return [{unique_col: mlos_subset.iloc[0][unique_col], "geometry": cluster_geom}]

    # Envelope for Voronoi calculation
    minx, miny, maxx, maxy = cluster_geom.bounds
    envelope = box(minx - 500.0, miny - 500.0, maxx + 500.0, maxy + 500.0)

    # Generate Voronoi diagram on MLoS points
    pts_multipoint = MultiPoint(unique_points.geometry.tolist())
    vor_geom_collection = voronoi_diagram(pts_multipoint, envelope=envelope)

    # Intersect each Voronoi polygon with the cluster geometry
    results = []
    for vor_poly in vor_geom_collection.geoms:
        sub_extent = vor_poly.intersection(cluster_geom)
        if sub_extent.is_empty or sub_extent.area <= 1.0:
            continue

        # Identify which MLoS point falls inside this Voronoi cell
        matched = unique_points[unique_points.geometry.intersects(vor_poly)]
        if not matched.empty:
            s_id = matched.iloc[0][unique_col]
            results.append({unique_col: s_id, "geometry": sub_extent})

    # Fallback safety: ensure all MLoS points are represented
    found_ids = {r[unique_col] for r in results}
    missing = unique_points[~unique_points[unique_col].isin(found_ids)]
    for _, m_row in missing.iterrows():
        results.append({unique_col: m_row[unique_col], "geometry": m_row.geometry.buffer(10.0)})

    return results


def associate_clusters_with_mlos(
        clustered_buildings: gpd.GeoDataFrame,
        cluster_extents: gpd.GeoDataFrame,
        mlos_gdf: gpd.GeoDataFrame,
        unique_col: str,
) -> gpd.GeoDataFrame:
    """
    Associates MLoS settlement records with physical building footprints and extents.
    The extents of the settlements given do not overlap each other; the caller clips them to each settlement's own
    Voronoi cell, which keeps them off every other settlement and inside the right ward.
    """
    logging.info("Associating MLoS points with physical building clusters...")
    mlos = mlos_gdf.to_crs(clustered_buildings.crs).copy()

    # 1. Spatial join MLoS points with cluster extents
    points_in_extents = mlos.sjoin(
        cluster_extents[["cluster_id", "geometry"]], how="left", predicate="intersects",
        lsuffix="_mlos", rsuffix="_extent"
    )

    # 2. Partition clusters to guarantee zero boundary overlaps
    partitioned_extents_list = []
    cluster_groups = points_in_extents.dropna(subset=["cluster_id"]).groupby("cluster_id")

    # Clusters intersecting at least 1 MLoS point
    intersected_cluster_ids = set()
    for c_id, group in cluster_groups:
        intersected_cluster_ids.add(c_id)
        c_geom = cluster_extents.loc[cluster_extents["cluster_id"] == c_id, "geometry"].iloc[0]
        parts = partition_multi_mlos_cluster(c_geom, group, unique_col)
        partitioned_extents_list.extend(parts)

    # Clusters with NO MLoS point inside: assign to nearest MLoS
    orphan_clusters = cluster_extents[~cluster_extents["cluster_id"].isin(intersected_cluster_ids)]
    if not orphan_clusters.empty:
        mlos_coords = np.vstack([mlos.geometry.x.values, mlos.geometry.y.values]).T
        tree = cKDTree(mlos_coords)
        for _, o_row in orphan_clusters.iterrows():
            c_centroid = o_row.geometry.centroid
            _, nearest_idx = tree.query([c_centroid.x, c_centroid.y])
            nearest_id = mlos.iloc[nearest_idx][unique_col]
            partitioned_extents_list.append({unique_col: nearest_id, "geometry": o_row.geometry})

    # Dissolve by settlement unique_code
    extents_df = gpd.GeoDataFrame(partitioned_extents_list, crs=clustered_buildings.crs)
    settlement_physical_extents = extents_df.dissolve(by=unique_col).reset_index()
    settlement_physical_extents["type"] = "PHYSICAL_BUILDING_EXTENT"

    # 3. Assign settlements to individual building footprints (via spatial join / centroid)
    logging.info("Assigning settlement identifiers to building footprints...")
    b_centroids = clustered_buildings.copy()
    b_centroids["centroid_geom"] = b_centroids.geometry.centroid
    b_centroids = b_centroids.set_geometry("centroid_geom")

    b_joined = gpd.sjoin(
        b_centroids,
        settlement_physical_extents[[unique_col, "geometry"]],
        how="left",
        predicate="intersects"
    )

    # Deduplicate in case a centroid lands exactly on a shared boundary edge between two polygons
    b_joined = b_joined[~b_joined.index.duplicated(keep="first")]
    clustered_buildings[unique_col] = b_joined[unique_col]

    # Safety fallback: fill any buildings that missed boundary intersection using nearest settlement centroid
    if clustered_buildings[unique_col].isna().any():
        unassigned_mask = clustered_buildings[unique_col].isna()
        ext_coords = np.vstack([
            settlement_physical_extents.geometry.centroid.x.values,
            settlement_physical_extents.geometry.centroid.y.values
        ]).T
        tree = cKDTree(ext_coords)
        b_unassigned = np.vstack([
            clustered_buildings.loc[unassigned_mask].geometry.centroid.x.values,
            clustered_buildings.loc[unassigned_mask].geometry.centroid.y.values
        ]).T
        _, nearest_ext_idx = tree.query(b_unassigned)
        clustered_buildings.loc[unassigned_mask, unique_col] = settlement_physical_extents[unique_col].iloc[
            nearest_ext_idx].values

    # Calculate building counts and areas per settlement
    b_metrics = clustered_buildings.groupby(unique_col).agg(
        building_count=("building_area_sqm", "count"),
        total_building_area_sqm=("building_area_sqm", "sum")
    ).reset_index()

    settlement_physical_extents = settlement_physical_extents.merge(b_metrics, on=unique_col, how="left")
    settlement_physical_extents["building_count"] = settlement_physical_extents["building_count"].fillna(0).astype(int)
    settlement_physical_extents["total_building_area_sqm"] = settlement_physical_extents[
        "total_building_area_sqm"].fillna(0.0)

    # Settlements with no buildings get no extent here: the caller gives them the buffer fallback, which keeps
    # their buffers off each other (a buffer per point here overlapped its neighbours' buffers).
    all_extents = settlement_physical_extents[
        [unique_col, "geometry", "type", "building_count", "total_building_area_sqm"]].copy()
    all_extents["extent_area_sqm"] = all_extents.geometry.area

    # Merge metadata from MLoS back into extents
    meta_cols = [c for c in mlos.columns if c not in ["geometry"]]
    final_extents = all_extents.merge(mlos[meta_cols], on=unique_col, how="left")
    final_extents = gpd.GeoDataFrame(final_extents, geometry="geometry", crs=clustered_buildings.crs)

    logging.info(f"Finalized {len(final_extents):,} settlement extents from building footprints.")
    return final_extents


def nearby_buildings(settlements: gpd.GeoDataFrame, buildings: Optional[gpd.GeoDataFrame], work_crs: Any,
                     radius_m: float = SEARCH_RADIUS_M) -> gpd.GeoDataFrame:
    """The buildings within radius_m of any settlement point, in work_crs (metres).

    From the state's buildings already loaded when they are given (a quick spatial-index lookup), else from the
    database."""
    if buildings is None:
        points = settlements.to_crs(4326).geometry
        wkts = points[~points.is_empty & points.notna()].to_wkt().tolist()
        found = ReadDBData(CONFIG['DATASETS']['obuildings'], True).read_by_geometry('dwithin', wkts) if wkts else None
    elif buildings.empty:
        found = None
    else:
        # A first cut in the buildings' own coordinates (in degrees, a slightly generous square), so only the few
        # buildings near the points are reprojected; the exact distance in metres is taken below.
        probe = settlements.to_crs(buildings.crs).geometry
        reach = radius_m / METRES_PER_DEGREE if buildings.crs.is_geographic else radius_m
        squares = shapely.box(probe.x - reach, probe.y - reach, probe.x + reach, probe.y + reach)
        _, hits = buildings.sindex.query(squares, predicate='intersects')
        found = buildings.iloc[np.unique(hits)]

    if found is None or found.empty:
        return gpd.GeoDataFrame(geometry=[], crs=work_crs)
    found = found.to_crs(work_crs)
    _, hits = found.sindex.query(settlements.to_crs(work_crs).geometry.buffer(radius_m), predicate='intersects')
    return found.iloc[np.unique(hits)].reset_index(drop=True)


def aspect_voronoi_approach(settlements: gpd.GeoDataFrame, unique_column: str,
                            buildings: Optional[gpd.GeoDataFrame] = None) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Settlement extents drawn from the building footprints around the settlement points.

    Returns (extents, settlements without one); both in the settlements' coordinate system. The extents are not yet
    clipped to each settlement's own Voronoi cell: fallback_voronoi_approach does that."""
    # Clustering distances and buffers are in metres: work in a projected system.
    work_crs = settlements.crs if settlements.crs is not None and settlements.crs.is_projected else CONFIG['PRJ_EPSG']
    settlement_view = settlements.loc[settlements.geometry.notna() & ~settlements.geometry.is_empty].to_crs(work_crs)
    close_buildings = nearby_buildings(settlement_view, buildings, work_crs)
    if close_buildings.empty or settlement_view.empty:
        return gpd.GeoDataFrame(columns=[unique_column, 'geometry'], geometry='geometry', crs=settlements.crs), settlements

    close_buildings = close_buildings[['geometry']].copy()
    close_buildings['building_area_sqm'] = close_buildings.geometry.area      # 0 for buildings stored as points
    logging.info(f"{len(close_buildings):,} buildings within {SEARCH_RADIUS_M:.0f} m of "
                 f"{len(settlement_view):,} settlements without a GRID3 extent")

    # Step 2: Density-based Clustering (DBSCAN)
    clustered_buildings = cluster_building_footprints(close_buildings)
    cluster_extents = generate_cluster_extents(clustered_buildings, CLUSTER_EXPANSION_BUFFER_M)
    settlement_extents = associate_clusters_with_mlos(
        clustered_buildings, cluster_extents, settlement_view, unique_column
    ).to_crs(settlements.crs)

    without_extent = settlements.loc[~settlements[unique_column].isin(settlement_extents[unique_column])]
    return settlement_extents, without_extent
