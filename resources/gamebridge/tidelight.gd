extends Node2D

## Terrain and Markers are editable TileMapLayers. Only the water tile is walkable.
const WATER := Vector2i(16, 0)
const SPAWN := Vector2i(17, 0)
const BEACON := Vector2i(18, 0)
const GATE := Vector2i(19, 0)

@export var move_budget: int = 0

var start_cell: Vector2i
var gate_cell: Vector2i
var current_cell: Vector2i
var beacons: Array[Vector2i] = []
var remaining: int = 0
var history: Array[Vector3i] = []
var finished: bool = false

@onready var terrain: TileMapLayer = $Board/Terrain
@onready var markers: TileMapLayer = $Board/Markers
@onready var player: AnimatedSprite2D = $Board/Player
@onready var status: Label = $Status


func _ready() -> void:
	var starts := markers.get_used_cells_by_id(0, SPAWN, 0)
	var gates := markers.get_used_cells_by_id(0, GATE, 0)
	beacons = markers.get_used_cells_by_id(0, BEACON, 0)
	if starts.size() != 1 or gates.size() != 1 or beacons.size() > 8 or move_budget < 1:
		_show_error()
		return
	for cell in markers.get_used_cells():
		if not _walkable(cell):
			_show_error()
			return
	start_cell = starts[0]
	gate_cell = gates[0]
	markers.erase_cell(start_cell)
	player.show()
	_restart()


func _show_error() -> void:
	status.text = "Check the two map layers and the move budget."
	set_process_unhandled_input(false)


func _walkable(cell: Vector2i) -> bool:
	return terrain.get_cell_source_id(cell) == 0 and terrain.get_cell_atlas_coords(cell) == WATER


func _restart() -> void:
	history.clear()
	for cell in beacons:
		markers.set_cell(cell, 0, BEACON)
	remaining = beacons.size()
	current_cell = start_cell
	player.flip_h = false
	_refresh()


func _move(direction: Vector2i) -> void:
	var target := current_cell + direction
	if finished or not _walkable(target):
		return
	var picked := markers.get_cell_atlas_coords(target) == BEACON
	history.append(Vector3i(current_cell.x, current_cell.y, int(picked)))
	current_cell = target
	if picked:
		markers.erase_cell(current_cell)
		remaining -= 1
	if direction.x != 0:
		player.flip_h = direction.x < 0
	_refresh()


func _undo() -> void:
	if history.is_empty():
		return
	var last: Vector3i = history.pop_back()
	if last.z == 1:
		markers.set_cell(current_cell, 0, BEACON)
		remaining += 1
	current_cell = Vector2i(last.x, last.y)
	_refresh()


func _refresh() -> void:
	player.position = terrain.map_to_local(current_cell)
	var left := move_budget - history.size()
	var won := remaining == 0 and current_cell == gate_cell
	finished = won or left <= 0
	if won:
		status.text = "Route complete   /   %d moves   /   R to play again" % history.size()
	elif left <= 0:
		status.text = "Out of moves   /   Z to undo or R to restart"
	elif remaining == 0:
		status.text = "Gate open   /   Reach the green ring   /   %d moves left" % left
	else:
		status.text = "Beacons   %d / %d      ·      %d moves left" % [
			beacons.size() - remaining, beacons.size(), left
		]


func _point_at(screen_point: Vector2) -> void:
	var direction := terrain.local_to_map(terrain.to_local(screen_point)) - current_cell
	if absi(direction.x) + absi(direction.y) == 1:
		_move(direction)


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		match event.keycode:
			KEY_W, KEY_UP:
				_move(Vector2i.UP)
			KEY_D, KEY_RIGHT:
				_move(Vector2i.RIGHT)
			KEY_S, KEY_DOWN:
				_move(Vector2i.DOWN)
			KEY_A, KEY_LEFT:
				_move(Vector2i.LEFT)
			KEY_Z:
				_undo()
			KEY_R:
				_restart()
	elif event is InputEventMouseButton and event.pressed and event.button_index == MOUSE_BUTTON_LEFT:
		_point_at(event.position)
	elif event is InputEventScreenTouch and event.pressed:
		_point_at(event.position)
